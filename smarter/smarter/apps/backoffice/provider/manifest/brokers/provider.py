# pylint: disable=W0718
"""
The broker of ``Provider`` manifests: what each cli and api verb does to a Provider.

A Provider is an LLM vendor's api that Smarter sends prompts to (see
:class:`~smarter.apps.backoffice.provider.models.Provider`). :class:`SAMProviderBroker` translates between its
manifest and its database row: ``apply`` creates or updates the Provider from the manifest, ``describe`` returns the
Provider as a manifest that can be applied again, ``get`` lists the Providers that the user may read, and ``delete``
removes one that nothing depends on. A Provider is ready once it is applied and verified, so ``deploy`` and
``undeploy`` are not implemented. Every response is journaled.
"""

import datetime
from typing import List, Optional, Type
from urllib.parse import urljoin

from django.db.models import Q, QuerySet
from django.http import HttpRequest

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
from smarter.apps.backoffice.provider.models import Provider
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
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROVIDER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

MAX_RESULTS = 1000
"""
Maximum number of results to return for list operations.

This limit helps prevent performance issues and excessive data retrieval.

TODO: Make this configurable via smarter_settings.
"""


class SAMProviderBrokerError(SAMBrokerError):
    """Base exception for Smarter API Provider Broker handling."""

    @property
    def get_formatted_err_message(self):
        """The error message prefix for Provider broker errors."""
        return "Smarter API Provider Manifest Broker Error"


class SAMProviderBroker(AbstractBroker[Provider, Provider]):
    """
    Smarter API Provider Manifest Broker.

    This class manages the lifecycle of Smarter API Provider manifests, including loading, validating, parsing, and mapping them to Django ORM models and Pydantic models for serialization and deserialization.
    **Responsibilities:**
      - Load and validate Smarter API YAML Provider manifests.
      - Parse manifests and initialize the corresponding Pydantic model (`SAMProvider`).
      - Interact with Django ORM models representing provider manifests.
      - Create, update, delete, and query Django ORM models.
      - Transform Django ORM models into Pydantic models for serialization/deserialization.

    **Example Usage:**

      .. code-block:: python

         broker = SAMProviderBroker()
         manifest = broker.manifest
         if manifest:
             print(manifest.apiVersion, manifest.kind)

    .. warning::

       If the manifest data or its metadata is missing, the manifest may not be initialized and `None` may be returned.

    .. seealso::

       - `SAMProvider` (Pydantic model)
       - Django ORM models: `smarter.apps.backoffice.provider.models.Provider`

    .. todo::

       Make the maximum results for list operations configurable via `smarter_settings`.
    """

    # override the base abstract manifest model with the Provider model
    _manifest: Optional[SAMProvider] = None
    _pydantic_model: Type[SAMProvider] = SAMProvider
    _provider: Optional[Provider] = None

    def __init__(self, *args, **kwargs) -> None:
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
        Return the Provider associated with this broker, if available.

        :returns: The `Provider` instance, or `None` if not set.

        **Example usage:**

        .. code-block:: python

           provider = broker.provider
           if provider:
               print(f"Provider name: {provider.name}")

        See Also:

           - :class:`smarter.apps.backoffice.provider.models.Provider`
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
        Convert the Smarter API Provider manifest (Pydantic model) into a dictionary suitable for Django ORM operations.

        :returns: A dictionary with keys and values formatted for Django ORM model assignment.

        .. note::

           Field names are automatically converted from camelCase to snake_case to match Django conventions.

        .. attention::

           The returned dictionary may include fields that are not editable in the Django ORM model. Ensure you filter out read-only fields before saving.

        **Example usage:**

        .. code-block:: python

           orm_data = broker.manifest_to_django_orm()
           for key, value in orm_data.items():
               setattr(user, key, value)
           user.save()

        See Also:

           - :meth:`django_orm_to_manifest_dict`
           - :class:`smarter.apps.core.account.models.Provider`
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
        Convert a Django ORM `Provider` model instance into a dictionary formatted for Pydantic manifest consumption.

        :returns: A dictionary representing the Smarter API Provider manifest, or `None` if the user is not set.

        .. note::

           Field names are automatically converted from snake_case to camelCase for compatibility with Pydantic models.

        :raises: :class:`SAMProviderBrokerError` if `self.user` is not set.

        **Example usage:**

        .. code-block:: python

           manifest_dict = broker.django_orm_to_manifest_dict()
           if manifest_dict:
               print(manifest_dict["spec"]["config"]["email"])

        See Also:

           - :meth:`manifest_to_django_orm`
           - :class:`SAMProvider`
           - :class:`smarter.apps.core.account.models.Provider`
           - :class:`smarter.lib.manifest.enum.SamKeys`
           - :class:`smarter.lib.manifest.enumSAMMetadataKeys`
           - :class:`smarter.lib.manifest.enumSAMProviderSpecKeys`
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
            can_activate=True,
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
        Get the Django REST Framework serializer class for the Smarter API Provider.

        :returns: The `ProviderSerializer` class.
        :rtype: Type[ModelSerializer]
        """
        return ProviderSerializer

    @property
    def formatted_class_name(self) -> str:
        """
        Return a formatted class name string for logging and diagnostics.

        :returns: A string representing the fully qualified class name, including the parent class.

        **Example usage:**

        .. code-block:: python

           logger.debug(broker.formatted_class_name)
        """
        parent_class = super().formatted_class_name
        return f"{parent_class}.{SAMProviderBroker.__name__}[{id(self)}]"

    @property
    def kind(self) -> str:
        """
        Return the manifest kind string for the Smarter API Provider.

        :returns: The manifest kind as a string (e.g., ``"Provider"``).

        **Example usage:**

        .. code-block:: python

           if broker.kind == "Provider":
               print("This broker handles Provider manifests.")
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMProvider]:
        """
        Get the manifest for the Smarter API Provider as a Pydantic model.

        :returns: A `SAMProvider` Pydantic model instance representing the Smarter API Provider manifest, or None if not initialized.

        .. note::

           The top-level manifest model (`SAMProvider`) must be explicitly initialized with manifest data, typically using ``**data`` from the client's manifest data.

        .. warning::

           If the manifest data or its metadata is missing, the manifest will not be initialized and None may be returned.

        **Example usage**::

            # Access the manifest property
            manifest = broker.manifest
            if manifest:
                print(manifest.apiVersion, manifest.kind)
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
    """The Django ORM model that holds the resource's name and owner: :class:`Provider`."""

    @property
    def ORMModelClass(self) -> Type[Provider]:
        """
        Return the model class associated with the Smarter API Provider.

        :returns: The `Provider` model class.

        **Example usage:**

        .. code-block:: python

           model_cls = broker.ORMModelClass
           provider_instance = model_cls.objects.get(name="example_provider")

        .. seealso::

           - :class:`smarter.apps.backoffice.provider.models.Provider`
        """
        return Provider

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Django model class associated with the Smarter API Provider manifest.

        :returns: The Django `Provider` model class.

        **Example usage:**

        .. code-block:: python

           user_cls = broker.ORMModelClass
           user = user_cls.objects.get(username="example_user")

        .. seealso::

           - :class:`smarter.apps.core.account.models.Provider`
           - :meth:`manifest_to_django_orm`
           - :meth:`django_orm_to_manifest_dict`
           - :class:`smarter.apps.SamKeys`
           - :class:`SAMMetadataKeys`
           - :class:`SAMProviderSpecKeys`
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
            base_url="https://api.acme-llm.com",
            api_key="sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
            api="openai-chat-completions",
            connectivity_test_path="https://api.acme-llm.com/api/v1/ping",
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
        Retrieve Smarter API Provider manifests as a list of serialized Pydantic models.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments, including optional filter parameters.

        :returns: A `SmarterJournaledJsonResponse` containing a list of user manifests and metadata.

        .. note::

           If a provider name is provided in `kwargs`, only manifests for that provider are returned; otherwise, all manifests for the account are listed.

        :raises: :class:`SAMProviderBrokerError`
           If serialization fails for any provider

        **Example usage:**

        .. code-block:: python

           response = broker.get(request, name="openai")
           print(response.data["spec"]["items"])

        See Also:

           - :class:`smarter.apps.backoffice.provider.serializers.ProviderSerializer`
           - :meth:`django_orm_to_manifest_dict`
           - :class:`smarter.lib.manifest.response.SmarterJournaledJsonResponse`
           - :class:`smarter.lib.manifest.enum.SamKeys`
           - :class:`smarter.lib.manifest.enum.SAMMetadataKeys`
           - :class:`smarter.lib.manifest.enum.SCLIResponseGet`
           - :class:`smarter.lib.manifest.enum.SCLIResponseGetData`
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
        Apply the manifest data to the Django ORM `Provider` model and persist changes to the database.

        .. note::

            tags are handled separately because they are of type TaggableManager and
            require a different method to set them.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: A `SmarterJournaledJsonResponse` containing the updated user manifest.

        .. note::

           This method copies the manifest data to the corresponding Django ORM model and saves the model instance. Logging is performed to record the invocation and parameters.

        .. attention::

           Fields in the manifest that are not editable (e.g., ``id``, ``date_joined``, ``last_login``, ``username``, ``is_superuser``) are removed before saving to the ORM model.

        :raises: :class:`SAMProviderBrokerError`
           If the user instance is not set or is invalid

        **Example usage:**

        .. code-block:: python

           response = broker.apply(request)
           print(response.data)

        See Also:

           - :meth:`manifest_to_django_orm`
           - :class:`smarter.apps.backoffice.provider.models.Provider`
           - :class:`SAMProviderBrokerError`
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
        self._save_provider(data, readonly_fields, api_key, command)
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
    ) -> None:
        """
        Copy the manifest's editable fields to the provider, creating it if needed, then save it and its tags.

        :param data: The manifest's fields, as the Django ORM names them. The read-only fields are removed from it.
        :param readonly_fields: The fields that a manifest cannot change.
        :param api_key: The provider's api key Secret, or None to keep the provider's.
        :param command: The cli command, for the error.
        :raises SAMProviderBrokerError: If the provider cannot be saved.
        """
        try:
            tags = data.get("tags", [])
            for field in readonly_fields:
                data.pop(field, None)
            if self.provider is None:
                self._provider = Provider(user_profile=self.user_profile)
            for key, value in data.items():
                setattr(self.provider, key, value)
            if not isinstance(self.provider, Provider):
                raise SAMProviderBrokerError("Provider is not set", thing=self.kind, command=command)
            if api_key:
                self.provider.api_key = api_key
            self.provider.save()
            self.provider.tags.set(tags)
        except Exception as e:
            raise SAMProviderBrokerError(
                f"Failed to apply {self.kind} {self.provider if isinstance(self.provider, Provider) else None}",
                thing=self.kind,
                command=command,
            ) from e

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            this is not implemented for the Smarter API Provider manifest.

        :raises: :class:`SAMBrokerNotImplementedError`
            Always raised to indicate that the prompt operation is not implemented for this manifest type.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: Never returns; always raises an exception.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Describe the Smarter API Provider manifest by retrieving the corresponding Django ORM `Provider` model instance.

        The Provider is the account's own, or else one with this name that the user may read, e.g.
        a built-in Provider that the Smarter admin shares with every account. See
        :meth:`smarter.apps.core.manifest.broker.AbstractBroker.readable_by_name`.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments, including the name of the Provider to describe.

        :returns: A `SmarterJournaledJsonResponse` containing the user manifest data.

        :raises: :class:`SAMBrokerNotFoundError`
           If the user may read no provider with the specified name.
        :raises: :class:`SAMProviderBrokerError`
           If serialization fails for the provider.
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
        """Return the resources that use a Provider.

        Proxies and Vectorstores refer to the Provider itself. LLMClients, plugins and Guardrails
        refer to a Provider by name (see :meth:`dependents_by_name`), so they only depend on this
        Provider when no other active Provider has the same name.

        :param instance: The Provider.
        :type instance: Provider
        :return: The Proxies, Vectorstores, LLMClients, plugins and Guardrails that use the Provider.
            The plugins have their own kinds.
        :rtype: SAMDependents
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
        """Return the resources that name a Provider, whichever Provider of that name each of them finds.

        An LLMClient names one for its prompts, and may name others for its images, speech and transcription, and for
        the variants of its experiment. A Guardrail keeps its provider in its ``config``, so Guardrails are filtered in
        Python, last, and only as far as :meth:`has_dependents` reads.

        :param name: The Provider's name.
        :type name: str
        :return: The LLMClients, plugins and Guardrails that name it. The plugins have their own kinds.
        :rtype: SAMDependents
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
        """Return the resources that a Provider uses: the Secret of its api key.

        :param instance: The Provider.
        :type instance: Provider
        :return: Its Secret.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        if instance.api_key_id is None:
            return [(SAMKinds.SECRET.value, Secret.objects.none())]
        return [(SAMKinds.SECRET.value, Secret.objects.filter(pk=instance.api_key_id))]

    @classmethod
    def providers_named(cls, name: Optional[str], user_profile: Optional[UserProfile]) -> QuerySet:
        """Return the Provider that a resource uses by name, as the one row of a QuerySet.

        An LLMClient, a plugin and a Guardrail name their Provider, rather than referring to one row.
        The name is resolved as a prompt resolves it: the active Provider of that name, ignoring case,
        that the resource's owner may read. An LLMClient without one uses the default Provider.

        :param name: The Provider's name, or None for the default Provider.
        :type name: Optional[str]
        :param user_profile: The owner of the resource that names it.
        :type user_profile: Optional[UserProfile]
        :return: The Provider, or no rows if there is none.
        :rtype: QuerySet
        """
        providers = Provider.objects.filter(is_active=True)
        providers = providers.filter(name__iexact=name) if name else providers.filter(is_default=True)
        if user_profile is not None:
            providers = providers.with_read_permission_for(user_profile.user)  # type: ignore[attr-defined]
        provider = providers.order_by("pk").first()
        return Provider.objects.filter(pk=provider.pk) if provider else Provider.objects.none()

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the resources that use this Provider.

        Proxies and Vectorstores refer to the Provider itself. LLMClients, plugins and Guardrails
        refer to a Provider by name, so they only depend on this Provider when no other active
        Provider has the same name.

        :return: A broker for each Proxy, Vectorstore, LLMClient, plugin and Guardrail that uses this Provider.
        :rtype: List[SAMDependency]
        """
        provider = self.provider
        if not provider and self.name and self.user_profile:
            provider = Provider.objects.filter(user_profile=self.user_profile, name=self.name).first()
        return self.dependency_brokers_for(provider)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Smarter API Provider manifest by removing the corresponding Django ORM `Provider` model instance.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments, including the username to delete.

        :returns: A `SmarterJournaledJsonResponse` indicating the result of the delete operation.

        :raises: :class:`SAMBrokerNotFoundError`
           If the provider with the specified name does not exist.
        :raises: :class:`SAMProviderBrokerError`
           If deletion fails for the provider.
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
        Deploy the Smarter API Provider manifest by activating the corresponding Django ORM `Provider` model instance.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises: :class:`SAMProviderBrokerError`
           If deployment fails for the user.

        :returns: A `SmarterJournaledJsonResponse` indicating the result of the deploy operation.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(message="Deploy not implemented", thing=self.kind, command=command)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Undeploy the Smarter API Provider manifest by deactivating the corresponding Django ORM `Provider` model instance.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises: :class:`SAMProviderBrokerError`
           If undeployment fails for the user.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(message="Undeploy not implemented", thing=self.kind, command=command)

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Retrieve logs related to the Smarter API Provider manifest.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: A `SmarterJournaledJsonResponse` whose logs are empty: a Provider keeps none.
        """
        return self.json_response_logs()
