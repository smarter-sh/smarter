# pylint: disable=W0718
"""
The broker of ``Provider`` manifests: what each cli and api command does to a Provider.

A Provider is an LLM vendor's api that Smarter sends prompts to (see
:class:`~smarter.apps.backoffice.provider.models.Provider`). :class:`SAMProviderBroker` translates between its manifest
and its database row:

- ``apply`` creates or updates the Provider from the manifest, and requests its verification;
- ``describe`` returns the Provider as a manifest, with its API key masked;
- ``get`` lists the account's Providers that the user may read;
- ``delete`` removes a Provider that nothing depends on.

A Provider serves every account that may read it, so only a superuser can apply or delete one. There is nothing to
deploy, so ``deploy`` and ``undeploy`` are not implemented. Every response is journaled.
"""

import datetime
from typing import List, Optional, Type
from urllib.parse import urljoin

from django.db.models import Q, QuerySet
from django.http import HttpRequest
from django.utils import timezone

from smarter.apps.backoffice.provider.manifest.enum import SAMProviderSpecKeys
from smarter.apps.backoffice.provider.manifest.models.provider.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.provider.manifest.models.provider.metadata import (
    SAMProviderMetadata,
)
from smarter.apps.backoffice.provider.manifest.models.provider.model import SAMProvider
from smarter.apps.backoffice.provider.manifest.models.provider.spec import (
    SAMProviderSpec,
    SAMProviderSpecProvider,
)
from smarter.apps.backoffice.provider.manifest.models.provider.status import (
    SAMProviderStatus,
)
from smarter.apps.backoffice.provider.models import (
    Provider,
    ProviderStatus,
    ProviderVerification,
)
from smarter.apps.backoffice.provider.serializers import ProviderSerializer
from smarter.apps.core.account.membership import valid_resource_owners_for_user
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
from smarter.apps.core.secret.models import Secret
from smarter.common.conf import smarter_settings
from smarter.common.utils.decorators import camel_case
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.typing import SmarterDictType, required


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the PROVIDER_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROVIDER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

MAX_RESULTS = 1000
"""The most Providers that a list should return.

Nothing reads it: :meth:`SAMProviderBroker.get` returns them all.
"""


VERIFIED_FIELDS = frozenset(
    {
        "api",
        "api_key",
        "base_url",
        "connectivity_test_path",
        "contact_email",
        "docs_url",
        "logo",
        "privacy_policy_url",
        "support_email",
        "terms_of_service_url",
        "website_url",
    }
)
"""
The Provider's fields that its verification checks.

A change to any of them makes the last verification out of date.
"""


class SAMProviderBrokerError(SAMBrokerError):
    """An error of a command on a Provider, which the api returns to the client as an error response."""

    @property
    def get_formatted_err_message(self):
        """
        Return the prefix of the error's message, which names the broker.

        :returns: ``Smarter API Provider Manifest Broker Error``.
        """
        return "Smarter API Provider Manifest Broker Error"


class SAMProviderBroker(AbstractBroker[Provider, Provider]):
    """
    Processes the cli and api commands on a Provider, whose manifest is a :class:`SAMProvider`.

    The api builds the broker of the manifest's kind, and calls the method that has the command's name, e.g.
    :meth:`apply`. The commands that every kind shares, and how a broker loads its manifest, are in
    :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.

    .. code-block:: python

        broker = SAMProviderBroker(request, manifest=manifest)
        broker.manifest.spec.provider.base_url  # https://api.acme-llm.com
        response = broker.apply(request)

    Other apps use two of its class methods: :meth:`providers_named`, for the Provider that a manifest names, and
    :meth:`dependents`, for the resources that use a Provider.
    """

    # override the base abstract manifest model with the Provider model
    _manifest: Optional[SAMProvider] = None
    _pydantic_model: Type[SAMProvider] = SAMProvider
    _provider: Optional[Provider] = None

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker, and log at DEBUG whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Its keyword arguments, e.g. ``name`` or ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def provider(self) -> Optional[Provider]:
        """
        Return the Provider that the command is about: the account's Provider that has the manifest's name.

        It is read from the database once, and then kept.

        :returns: The Provider, or None if the account has none of this name.
        """
        if self._provider is None and self.name and self.account:
            self._provider = Provider.objects.filter(user_profile__account=self.account, name=self.name).first()
        return self._provider

    @property
    def logo_url(self) -> Optional[str]:
        """
        Return the Provider's logo as a URL, if it has one.

        A manifest may set the logo to an absolute URL, which the ImageField
        stores as its file name. Return that as-is: ``logo.url`` would
        prefix it with the storage backend's base URL, which yields a bogus
        CDN URL under S3 and an invalid relative path under FileSystemStorage.

        A stored logo's ``logo.url`` is absolute under S3, but a relative path
        under FileSystemStorage (no AWS configured, as in CI). Join a relative
        path onto ``smarter_settings.environment_url`` so the manifest always
        carries an absolute URL.

        :returns: The logo URL, or `None` if the Provider has no logo.
        """
        if not self.provider or not self.provider.logo:
            return None
        logo_name = self.provider.logo.name
        if logo_name and SmarterValidator.is_valid_url(logo_name):
            return logo_name
        url = self.provider.logo.url
        if SmarterValidator.is_valid_url(url):
            return url
        return urljoin(smarter_settings.environment_url, url)

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Return the manifest's metadata and its ``spec.provider`` as the fields of the ``Provider`` model.

        The names are converted to snake case, e.g. ``baseUrl`` to ``base_url``. The name comes from the metadata, not
        from ``spec.provider``. The result has fields that a manifest can't change, which :meth:`apply` removes, and its
        ``api_key`` is the name of a Secret.

        :returns: The fields, by name.
        :raises SAMProviderBrokerError: If there is no manifest, or it can't be converted.
        """
        metadata = super().manifest_to_django_orm()
        if not isinstance(self.manifest, SAMProvider):
            raise SAMProviderBrokerError(
                f"Invalid manifest type for {self.kind} broker: {type(self.manifest)}", thing=self.kind
            )
        dump = self.to_snake_case(self.manifest.spec.provider.model_dump())
        if not isinstance(dump, dict):
            raise SAMProviderBrokerError(
                f"Failed to convert {self.kind} {self.manifest.metadata.name} provider spec to dict", thing=self.kind
            )
        # the metadata name, rather than the spec's, identifies the Provider, as with every other kind.
        return {**dump, **metadata}

    @camel_case()
    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Return the Provider as a manifest, whose names are in camel case.

        ``apiKey`` is ``*****`` if the Provider has a key, so the manifest must be given the name of its Secret before
        it can be applied. The version, the tags and the annotations are always the same, whatever the Provider's own
        are.

        :returns: The manifest, with its ``status``.
        :raises SAMProviderBrokerError: If the broker has no Provider.
        """
        if not isinstance(self.provider, Provider):
            raise SAMProviderBrokerError(f"Expected type Provider but got {type(self.provider)}", thing=self.kind)

        metadata = SAMProviderMetadata(
            name=self.provider.name,
            description=self.provider.description,
            version="1.0.0",
            tags=["example", "provider", "smarter-api"],
            annotations={
                "smarter.sh/provider": self.provider.name,
                "smarter.sh/created_by": "smarter_provider_broker",
            },
        )
        spec_provider = SAMProviderSpecProvider(
            name=self.provider.name,
            description=self.provider.description,
            base_url=self.provider.base_url,
            api_key="*****" if self.provider.api_key else None,
            api=self.provider.api,  # type: ignore[arg-type]
            connectivity_test_path=self.provider.connectivity_test_path,
            logo=self.logo_url,
            website_url=self.provider.website_url,
            contact_email=self.provider.contact_email,
            support_email=self.provider.support_email,
            terms_of_service_url=self.provider.terms_of_service_url,
            docs_url=self.provider.docs_url,
            privacy_policy_url=self.provider.privacy_policy_url,
        )
        spec = SAMProviderSpec(
            sharing=self.provider.sharing,  # type: ignore[arg-type]
            provider=spec_provider,
        )
        status = SAMProviderStatus(
            recordLocator=self.provider.record_locator,
            created=required(self.provider.created_at, "provider.created_at"),
            modified=required(self.provider.updated_at, "provider.updated_at"),
            is_active=self.provider.is_active,
            is_flagged=self.provider.is_flagged,
            is_deprecated=self.provider.is_deprecated,
            is_suspended=self.provider.is_suspended,
            is_verified=self.provider.is_verified,
            ownership_requested=self.provider.ownership_requested if self.provider.ownership_requested else None,
            contact_email_verified=self.provider.contact_email_verified,
            support_email_verified=self.provider.support_email_verified,
            tos_accepted_at=self.provider.tos_accepted_at,
            tos_accepted_by=self.provider.tos_accepted_by.email if self.provider.tos_accepted_by else None,
            can_activate=self.provider.can_activate,
        )

        provider_model = SAMProvider(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=metadata,
            spec=spec,
            status=status,
        )

        return provider_model.model_dump()

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def SerializerClass(self) -> Type[ProviderSerializer]:
        """
        Return the serializer of a Provider, whose fields are the columns that ``get`` shows.

        :returns: The ``ProviderSerializer`` class.
        """
        return ProviderSerializer

    @property
    def formatted_class_name(self) -> str:
        """
        Return the broker's name for the log, with the identity of this instance.

        :returns: The name of the parent class, followed by this class's name and the object's id.
        """
        parent_class = super().formatted_class_name
        return f"{parent_class}.{SAMProviderBroker.__name__}[{id(self)}]"

    @property
    def kind(self) -> str:
        """
        Return the kind of manifest that the broker processes.

        :returns: ``Provider``.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMProvider]:
        """
        Return the manifest as a Pydantic model, which is validated at the first use and then kept.

        :returns: The manifest, or None if the broker was given none, e.g. for ``get``.
        :raises SAMProviderBrokerError: If the broker holds the manifest of another kind.
        :raises pydantic.ValidationError: If the manifest isn't a valid Provider manifest.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMProvider):
                raise SAMProviderBrokerError(
                    f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                )
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMProvider.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    ORMMetaModelClass = Provider
    """The Django model that holds the resource's name and owner: ``Provider``."""

    @property
    def ORMModelClass(self) -> Type[Provider]:
        """
        Return the Django model of the broker's kind.

        :returns: The ``Provider`` class.
        """
        return Provider

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest, for the cli's ``manifest`` command.

        The example sets every field, including those of ``status``, which are ignored when a manifest is applied. It is
        built with the Pydantic models, so it is always valid.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A response that contains the manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)

        metadata = SAMProviderMetadata(
            name="acme_llm_company",
            description="an example provider manifest for the Smarter API Provider",
            version="1.0.0",
            tags=["example", "provider", "smarter-api"],
            annotations={
                "smarter.sh/provider": "example_provider",
                "smarter.sh/created_by": "smarter_provider_broker",
            },
        )
        spec_provider = SAMProviderSpecProvider(
            name="acme_llm_company",
            description="Leading provider of innovative LLM solutions.",
            base_url="https://api.acme-llm.com/v1/",
            api_key="acme_api_key",
            api="openai-chat-completions",
            connectivity_test_path="/models",
            logo="https://www.acme-llm.com/assets/logo.png",
            website_url="https://www.acme-llm.com",
            contact_email="contact@acme-llm.com",
            support_email="support@acme-llm.com",
            terms_of_service_url="https://www.acme-llm.com/terms",
            docs_url="https://docs.acme-llm.com",
            privacy_policy_url="https://www.acme-llm.com/privacy",
        )
        spec = SAMProviderSpec(provider=spec_provider)
        status = SAMProviderStatus(
            recordLocator="example_record_locator",
            created=datetime.datetime(2024, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc),
            modified=datetime.datetime(2024, 1, 15, 12, 0, 0, tzinfo=datetime.timezone.utc),
            is_active=True,
            is_flagged=False,
            is_deprecated=False,
            is_suspended=False,
            is_verified=True,
            ownership_requested="ceo@acme-llm.com",
            contact_email_verified=datetime.datetime(2024, 1, 2, 0, 0, 0, tzinfo=datetime.timezone.utc),
            support_email_verified=datetime.datetime(2024, 1, 2, 0, 0, 0, tzinfo=datetime.timezone.utc),
            tos_accepted_at=datetime.datetime(2024, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc),
            tos_accepted_by="ceo@acme-llm.com",
            can_activate=True,
        )

        provider_model = SAMProvider(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=metadata,
            spec=spec,
            status=status,
        )

        return self.json_response_ok(command=command, data=provider_model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        List the account's Providers that the user may read, for the cli's ``get`` command.

        The Smarter admin's built-in Providers are listed only for the Smarter admin's own account.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: ``name`` returns only the Provider of this name. An annotation selector returns only the
            Providers that match it.
        :returns: A response that contains the Providers, as manifests, and the titles of the columns.
        :raises SAMProviderBrokerError: If a Provider can't be converted to a manifest.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        name: Optional[str] = kwargs.get(SAMMetadataKeys.NAME.value, None)
        items: list[SmarterDictType] = []
        if name:
            queryset = Provider.objects.filter(user_profile__account=self.account, name=name)
        else:
            queryset = Provider.objects.filter(user_profile__account=self.account)
        if isinstance(self.user, User):
            # another user's private provider is not listed.
            queryset = Provider.restrict_readable(queryset, self.user)
        providers = [*self.filter_by_annotation_selector(queryset, kwargs)]

        # iterate over the QuerySet and use the manifest controller to create a Pydantic model dump for each Plugin
        for provider in providers:
            if provider.user_profile in valid_resource_owners_for_user(self.user_profile):
                try:
                    self._provider = provider
                    model_dump = self.django_orm_to_manifest_dict()
                    if not model_dump:
                        raise SAMProviderBrokerError(
                            f"Model dump failed for {self.kind} {provider.name}", thing=self.kind, command=command
                        )
                    items.append(model_dump)
                except Exception as e:
                    raise SAMProviderBrokerError(
                        f"Model dump failed for {self.kind} {provider.name}", thing=self.kind, command=command
                    ) from e
        data: SmarterDictType = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: self.params,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=ProviderSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the Provider that the manifest describes, for the cli's ``apply`` command.

        ``apiKey`` names a Secret that the user owns. If the manifest has none, the Provider keeps its key. The fields
        that a manifest can't change, e.g. ``is_active`` and ``status``, are ignored.

        A new Provider is inactive until it is verified. ``apply`` requests that verification, which runs in a Celery
        task and activates a Provider that passes: see :meth:`_request_verification`. The superuser who applies the
        manifest vouches for its email addresses, and accepts the vendor's terms of service.

        .. code-block:: yaml

            apiVersion: smarter.sh/v1
            kind: Provider
            metadata:
              name: acme_llm_company
              description: Our own LLM server
              version: 1.0.0
            spec:
              provider:
                name: acme_llm_company
                description: Our own LLM server
                baseUrl: https://api.acme-llm.com/v1/
                apiKey: acme_api_key # the name of a Secret
                api: openai-chat-completions
                connectivityTestPath: /models

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A response that says what was applied.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If the user has no Secret of the name in ``apiKey``.
        :raises SAMProviderBrokerError: If the request has no user, or the Provider can't be saved.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.user:
            raise SAMProviderBrokerError(
                message="User must be set to apply provider manifest.",
                thing=self.kind,
                command=command,
            )
        self.constrain_to_superuser(command)

        readonly_fields = [
            "id",
            "account",
            "owner",
            SAMProviderSpecKeys.STATUS.value,
            SAMProviderSpecKeys.IS_ACTIVE.value,
            SAMProviderSpecKeys.IS_VERIFIED.value,
            SAMProviderSpecKeys.IS_FEATURED.value,
            SAMProviderSpecKeys.IS_DEPRECATED.value,
            SAMProviderSpecKeys.IS_FLAGGED.value,
            SAMProviderSpecKeys.IS_SUSPENDED.value,
            SAMProviderSpecKeys.TOS_ACCEPTED_AT.value,
            SAMProviderSpecKeys.TOS_ACCEPTED_BY.value,
            "tags",
        ]
        data = self.manifest_to_django_orm()
        # the manifest's api key is the name of a Secret, rather than the Secret itself.
        api_key_name = data.pop(SAMProviderSpecKeys.API_KEY.value, None)
        api_key = self._get_api_key_secret(api_key_name, command)
        changed_fields = self._save_provider(data, readonly_fields, api_key, command)
        self._request_verification(changed_fields)
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def _get_api_key_secret(self, api_key_name: Optional[str], command: SmarterJournalCliCommands) -> Optional[Secret]:
        """
        Return the Secret that the manifest names as the provider's api key.

        :param api_key_name: The Secret's name, or None if the manifest names none.
        :param command: The cli command, for the error.
        :returns: The Secret, or None if the manifest names none.
        :raises SAMBrokerNotFoundError: If the user profile has no Secret of this name.
        """
        if not api_key_name:
            return None
        try:
            api_key = Secret.get_cached_object(invalidate=True, name=api_key_name, user_profile=self.user_profile)
        except Secret.DoesNotExist as e:
            raise SAMBrokerNotFoundError(
                f"Failed to apply {self.kind} {self.name}. Secret {api_key_name} not found",
                thing=self.kind,
                command=command,
            ) from e
        return api_key

    def _save_provider(
        self,
        data: SmarterDictType,
        readonly_fields: list[str],
        api_key: Optional[Secret],
        command: SmarterJournalCliCommands,
    ) -> list[str]:
        """
        Copy the manifest's editable fields to the provider, creating it if needed, then save it and its tags.

        It also records the acceptances that the verification checks: see :meth:`_record_acceptances`.

        :param data: The manifest's fields, as the Django ORM names them. The read-only fields are removed from it.
        :param readonly_fields: The fields that a manifest cannot change.
        :param api_key: The provider's api key Secret, or None to keep the provider's.
        :param command: The cli command, for the error.
        :returns: The names of the fields whose values changed.
        :raises SAMProviderBrokerError: If the provider cannot be saved.
        """
        try:
            tags = data.get("tags", [])
            for field in readonly_fields:
                data.pop(field, None)
            if self.provider is None:
                self._provider = Provider(user_profile=self.user_profile)
            provider = self.provider
            if not isinstance(provider, Provider):
                raise SAMProviderBrokerError("Provider is not set", thing=self.kind, command=command)
            if api_key:
                data[SAMProviderSpecKeys.API_KEY.value] = api_key
            changed_fields = self.assign_changed_fields(provider, data)
            self._record_acceptances(provider, changed_fields)
            provider.save()
            provider.tags.set(tags)
        except Exception as e:
            raise SAMProviderBrokerError(
                f"Failed to apply {self.kind} {self.provider if isinstance(self.provider, Provider) else None}",
                thing=self.kind,
                command=command,
            ) from e
        return changed_fields

    def _record_acceptances(self, provider: Provider, changed_fields: list[str]) -> None:
        """
        Record that the user vouches for the provider's email addresses, and accepts the vendor's terms of service.

        Nothing else can record them for a Provider that a manifest creates, and it can't be verified without them. An
        existing date is kept until the address, or the url of the terms, changes.

        :param provider: The provider, which is not saved.
        :param changed_fields: The names of the fields that the manifest changed.
        """
        now = timezone.now()
        if provider.contact_email_verified is None or "contact_email" in changed_fields:
            provider.contact_email_verified = now if provider.contact_email else None
        if provider.support_email_verified is None or "support_email" in changed_fields:
            provider.support_email_verified = now if provider.support_email else None
        accept_terms = not provider.tos_accepted or "terms_of_service_url" in changed_fields
        if accept_terms and isinstance(self.user, User):
            provider.tos_accepted_at = now
            provider.tos_accepted_by = self.user

    def _request_verification(self, changed_fields: list[str]) -> None:
        """
        Request the provider's verification, unless its last one still holds or an admin has disabled the provider.

        A verified provider is verified again only when a field that the verification checks has changed. The results of
        its earlier checks are then deleted, because they describe the old values. A provider that is deprecated,
        suspended or flagged keeps its status: verifying it would only mark it as failed.

        :param changed_fields: The names of the fields that the manifest changed.
        """
        provider = self.provider
        if provider is None:
            return
        if provider.is_deprecated or provider.is_suspended or provider.is_flagged:
            logger.warning("%s is deprecated, suspended or flagged, so it is not verified.", provider.name)
            return
        changed_checks = VERIFIED_FIELDS.intersection(changed_fields)
        if changed_checks:
            ProviderVerification.objects.filter(provider=provider).delete()
        elif provider.status == ProviderStatus.VERIFIED:
            return
        provider.verify()

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: a Provider can't be prompted.

        An LLMClient that uses the Provider can.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a Provider as a manifest, for the cli's ``describe`` command.

        The Provider is the account's own, or else one of this name that the user may read, e.g. a built-in Provider
        that the Smarter admin shares with every account. See
        :meth:`~smarter.apps.core.manifest.broker.AbstractBroker.readable_by_name`. Its API key is masked.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: ``name`` is the Provider's name, if the broker has none.
        :returns: A response that contains the manifest.
        :raises SAMBrokerNotFoundError: If the user may read no Provider of this name.
        :raises SAMProviderBrokerError: If the Provider can't be converted to a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)

        name = self.name or kwargs.get("name")
        owned = None
        if name and isinstance(self.user, User):
            accounts_providers = Provider.objects.filter(user_profile__account=self.account, name=name)
            # leave out other users' private providers.
            owned = Provider.restrict_readable(accounts_providers, self.user).first()
        self._provider = self.readable_by_name(Provider, owned, name=name)  # type: ignore[assignment]
        if not self._provider:
            raise SAMBrokerNotFoundError(
                f"Failed to describe {self.kind} {name}. Not found", thing=self.kind, command=command
            )

        if self.provider:
            try:
                data = self.django_orm_to_manifest_dict()
                return self.json_response_ok(command=command, data=data)
            except Exception as e:
                raise SAMProviderBrokerError(
                    f"Failed to describe {self.kind} {self.provider.name}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotReadyError(f"{self.kind} not ready", thing=self.kind, command=command)

    @classmethod
    def dependents(cls, instance: Provider) -> SAMDependents:
        """
        Return the resources that use a Provider.

        Proxies and Vectorstores refer to the Provider itself. LLMClients, plugins and Guardrails refer to a Provider by
        name (see :meth:`dependents_by_name`), so they depend on this Provider only when no other active Provider has
        the same name.

        :param instance: The Provider.
        :returns: The Proxies, Vectorstores, LLMClients, plugins and Guardrails that use the Provider. The plugins have
            their own kinds.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.proxy.models import Proxy
        from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        retval: SAMDependents = [
            (SAMKinds.PROXY.value, Proxy.objects.filter(provider=instance)),
            (SAMKinds.VECTORSTORE.value, VectorstoreMeta.objects.filter(embeddings_provider=instance)),
        ]
        name = instance.name
        if Provider.objects.filter(name__iexact=name, is_active=True).exclude(pk=instance.pk).exists():
            return retval
        return retval + cls.dependents_by_name(name)

    @classmethod
    def dependents_by_name(cls, name: str) -> SAMDependents:
        """
        Return the resources that name a Provider, whichever Provider of that name each of them finds.

        An LLMClient names one for its prompts, and may name others for its images, speech and transcription, and for
        the variants of its experiment. A Guardrail keeps its provider in its ``config``, so Guardrails are filtered in
        Python, last, and only as far as :meth:`has_dependents` reads.

        :param name: The Provider's name.
        :returns: The LLMClients, plugins and Guardrails that name it. The plugins have their own kinds.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.guardrail.models import Guardrail
        from smarter.apps.backoffice.llmtool.models import PluginMeta, PluginPrompt
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.dependencies import (
            experiment_provider_names,
        )
        from smarter.apps.frontoffice.llmclient.models import LLMClient

        # an experiment's variants are a list, which the database can't search by a field of its items.
        experimenter_pks = []
        for llmclient in LLMClient.objects.filter(experiment__isnull=False).only("pk", "experiment"):
            variant_names = [variant_name.lower() for variant_name in experiment_provider_names(llmclient)]
            if name.lower() in variant_names:
                experimenter_pks.append(llmclient.pk)
        llmclients = LLMClient.objects.filter(
            Q(provider__iexact=name)
            | Q(media__images__provider__iexact=name)
            | Q(media__speech__provider__iexact=name)
            | Q(media__transcription__provider__iexact=name)
            | Q(pk__in=experimenter_pks)
        )
        plugins = PluginMeta.objects.filter(
            id__in=PluginPrompt.objects.filter(provider__iexact=name).values("plugin_id")
        )
        guardrails = (
            guardrail
            for guardrail in Guardrail.objects.all().iterator()
            if str((guardrail.config or {}).get("provider") or "").lower() == name.lower()
        )
        return [
            (SAMKinds.LLM_CLIENT.value, llmclients),
            (None, plugins),
            (SAMKinds.GUARDRAIL.value, guardrails),
        ]

    @classmethod
    def references(cls, instance: Provider) -> SAMDependents:
        """
        Return the resources that a Provider uses: the Secret of its API key.

        :param instance: The Provider.
        :returns: Its Secret, or no rows if it has no API key.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        if instance.api_key_id is None:
            return [(SAMKinds.SECRET.value, Secret.objects.none())]
        return [(SAMKinds.SECRET.value, Secret.objects.filter(pk=instance.api_key_id))]

    @classmethod
    def providers_named(cls, name: Optional[str], user_profile: Optional[UserProfile]) -> QuerySet:
        """
        Return the Provider that a resource uses by name, as the one row of a QuerySet.

        An LLMClient, a plugin and a Guardrail name their Provider, rather than referring to one row. The name is
        resolved as a prompt resolves it: the active Provider of that name, ignoring case, that the resource's owner may
        read. An LLMClient without one uses the default Provider.

        :param name: The Provider's name, or None for the default Provider.
        :param user_profile: The owner of the resource that names it, or None to ignore read permissions.
        :returns: The Provider, or no rows if there is none.
        """
        providers = Provider.objects.filter(is_active=True)
        providers = providers.filter(name__iexact=name) if name else providers.filter(is_default=True)
        if user_profile is not None:
            providers = providers.with_read_permission_for(user_profile.user)  # type: ignore[attr-defined]
        provider = providers.order_by("pk").first()
        return Provider.objects.filter(pk=provider.pk) if provider else Provider.objects.none()

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for each resource that uses the Provider, which prevents the Provider's deletion.

        See :meth:`dependents` for which resources those are.

        :returns: A broker for each Proxy, Vectorstore, LLMClient, plugin and Guardrail that uses this Provider.
        """
        provider = self.provider
        if not provider and self.name and self.user_profile:
            provider = Provider.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self.dependency_brokers_for(provider)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the user's Provider of the name in the request, for the cli's ``delete`` command.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty response.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If the user owns no Provider of this name.
        :raises SAMBrokerDependenciesError: If a resource depends on the Provider.
        :raises SAMProviderBrokerError: If the request has no user, or the Provider can't be deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)

        if not self.user:
            raise SAMProviderBrokerError(
                message="User must be set to delete provider.",
                thing=self.kind,
                command=command,
            )
        self.constrain_to_superuser(command)

        if not isinstance(self.params, dict):
            raise SAMBrokerNotImplementedError(message="Params must be a dictionary", thing=self.kind, command=command)
        name = self.params.get("name")
        try:
            provider = Provider.objects.get(user_profile=self.user_profile, name=name)
        except Provider.DoesNotExist as e:
            raise SAMBrokerNotFoundError(
                f"Failed to delete {self.kind} {name}. Not found", thing=self.kind, command=command
            ) from e

        self._provider = provider
        self.verify_no_dependencies(command)
        if provider:
            try:
                provider.delete()
                self._provider = None
                self.cache_invalidations()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                raise SAMProviderBrokerError(
                    f"Failed to delete {self.kind} {provider.name}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotReadyError(f"{self.kind} not ready", thing=self.kind, command=command)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: a Provider can't be deployed.

        LLMClients can use it as soon as it is active.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(message="Deploy not implemented", thing=self.kind, command=command)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: a Provider can't be undeployed.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(message="Undeploy not implemented", thing=self.kind, command=command)

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an empty log, for the cli's ``logs`` command, since a Provider keeps none.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A response whose logs are empty.
        """
        return self.json_response_logs()
