# pylint: disable=W0718,R0904
"""
The broker of the kind Proxy, which carries out the ``smarter`` cli's commands.

- ``apply`` creates or updates the user's Proxy from its manifest. The names in the ``spec`` are resolved to resources:
  ``provider`` to a Provider that the user may read, ``apiKey`` to a Secret that they may manage, ``customDomain`` to a
  CustomDomain of their account, and ``guardrails`` to Guardrails that they may use.
- ``describe`` returns the manifest, with the Proxy's url, which is its custom domain's once the domain is verified, and
  the url and Secret that it forwards with.
- ``get`` lists the Proxies that the user may read, including the built-in ones.
- ``delete`` deletes the user's Proxy.

A Proxy works as soon as it is applied, and on its custom domain as soon as that is verified, so ``deploy``,
``undeploy``, ``logs`` and ``prompt`` are not implemented.
"""

import datetime
from typing import List, Optional, Type
from urllib.parse import urljoin

from django.db import transaction
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.proxy.caching import (
    invalidate_all_cached_proxies_for_user_profile,
)
from smarter.apps.backoffice.proxy.custom_domains import (
    ProxyCustomDomainError,
    ProxyCustomDomainNotFoundError,
    check_custom_host_is_free,
    resolve_custom_domain,
)
from smarter.apps.backoffice.proxy.exceptions import ProxyNotFoundError
from smarter.apps.backoffice.proxy.manifest.models.proxy.const import MANIFEST_KIND
from smarter.apps.backoffice.proxy.manifest.models.proxy.metadata import (
    SAMProxyMetadata,
)
from smarter.apps.backoffice.proxy.manifest.models.proxy.model import SAMProxy
from smarter.apps.backoffice.proxy.manifest.models.proxy.spec import (
    SAMProxySpec,
    SAMProxySpecAuth,
)
from smarter.apps.backoffice.proxy.manifest.models.proxy.status import SAMProxyStatus
from smarter.apps.backoffice.proxy.models import Proxy, ProxyGuardrails
from smarter.apps.backoffice.proxy.serializers import ProxySerializer
from smarter.apps.backoffice.proxy.services import resolve_proxy
from smarter.apps.backoffice.proxy.signals import broker_ready
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
    rows_with_pk,
)
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.utils import resolve_secret
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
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

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000
"""The most Proxies that :meth:`SAMProxyBroker.get` returns."""


def proxy_spec_to_django_orm(spec: SAMProxySpec) -> SmarterDictType:
    """
    Return the Proxy fields that a spec sets directly.

    The broker resolves the others by name: the Provider, the Secret and the custom domain.

    :param spec: The spec.
    :returns: The fields, by name.
    """
    return {
        "base_url": spec.baseUrl or "",
        "auth_header": spec.auth.header,
        "auth_scheme": spec.auth.scheme,
        "headers": dict(spec.headers),
        "allowed_paths": list(spec.allowedPaths),
        "timeout": spec.timeout,
        "is_active": spec.isActive,
        "journal_bodies": spec.journalBodies,
    }


def guardrail_names(proxy: Proxy) -> list[str]:
    """
    Return the names of a Proxy's Guardrails, as its ``spec.guardrails`` lists them.

    :param proxy: The Proxy.
    :returns: The names, in order of the Guardrails' priority.
    """
    links = (
        ProxyGuardrails.objects.filter(proxy=proxy)
        .select_related("guardrail")
        .order_by("guardrail__priority", "guardrail__id")
    )
    names = [link.guardrail.name for link in links]
    return names


def django_orm_to_proxy_spec(proxy: Proxy) -> SAMProxySpec:
    """
    Return the spec of a Proxy, as it would be applied.

    It names a Secret only if the Proxy has one of its own, not when it uses the Provider's.

    :param proxy: The Proxy.
    :returns: The spec.
    """
    return SAMProxySpec(
        sharing=proxy.sharing,  # type: ignore[arg-type]
        provider=proxy.provider.name,
        apiKey=proxy.api_key_secret.name if proxy.api_key_secret else None,
        baseUrl=proxy.base_url or None,
        auth=SAMProxySpecAuth(header=proxy.auth_header, scheme=proxy.auth_scheme),
        headers=proxy.headers or {},
        allowedPaths=proxy.allowed_paths or [],
        timeout=proxy.timeout,
        isActive=proxy.is_active,
        journalBodies=proxy.journal_bodies,
        customDomain=proxy.custom_domain.name if proxy.custom_domain else None,
        guardrails=guardrail_names(proxy) if proxy.pk else None,
    )


def manifest_json(model: SAMProxy) -> SmarterDictType:
    """
    Return a Proxy's manifest as ``describe`` and ``example`` show it, without the fields that aren't set.

    ``spec.customDomain`` is shown even when it is not set, as null, so that the manifest shows where a custom domain
    goes.

    :param model: The manifest.
    :returns: The manifest, as JSON.
    """
    retval = model.model_dump(mode="json", exclude_none=True)
    spec = retval["spec"]
    spec.setdefault("customDomain", None)
    return retval


def proxy_url(proxy: Proxy) -> Optional[str]:
    """
    Return the absolute url at which a Proxy answers.

    It is the custom domain's, once the domain is verified, or else the platform's.

    :param proxy: The Proxy.
    :returns: The url, e.g. ``https://openai.llm.example.com/``, or None if the Proxy's endpoints are disabled.
    """
    custom_url = proxy.custom_url
    if custom_url:
        return custom_url
    if not proxy.url:
        return None
    url = urljoin(smarter_settings.environment_url, proxy.url)
    return url


class SAMProxyBrokerError(SAMBrokerError):
    """The base class of the errors of :class:`SAMProxyBroker`."""

    @property
    def get_formatted_err_message(self):
        """
        Return the start of the errors' messages.

        :returns: The text.
        """
        return "Smarter API Proxy Manifest Broker Error"


class SAMProxyBroker(AbstractBroker[Proxy, Proxy]):
    """
    The broker of the kind Proxy, which converts between its manifests and the :class:`Proxy` model.

    The resources that a manifest names are stored as foreign keys, and rendered as names. The API key itself is never
    rendered.

    .. code-block:: python

        broker = SAMProxyBroker(request=request, account=account, manifest=manifest)
        response = broker.apply(request)
    """

    _manifest: Optional[SAMProxy] = None
    _pydantic_model: Type[SAMProxy] = SAMProxy
    _proxy: Optional[Proxy] = None
    _name: Optional[str] = None
    _ready: bool = False

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker.

        :param args: Positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Keyword arguments of the same class, e.g. ``request``, ``account``, ``name`` and ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def SerializerClass(self) -> Type[ModelSerializer]:
        """
        Return the serializer of the listed Proxies.

        :returns: :class:`~smarter.apps.backoffice.proxy.serializers.ProxySerializer`.
        """
        return ProxySerializer

    @property
    def ready(self) -> bool:
        """
        Return whether the broker can carry out a command: it has a manifest, or an account.

        The ``broker_ready`` signal is sent the first time that it is.

        :returns: True if it is ready.
        """
        if self._ready:
            return self._ready
        if not super().ready:
            return False
        if self.manifest is not None or self.account is not None:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def proxy(self) -> Optional[Proxy]:
        """
        Return the user's own Proxy of the broker's name.

        Only :meth:`apply` creates one.

        :returns: The Proxy, or None if there is none.
        """
        if self._proxy:
            return self._proxy
        if not self.user_profile or not self.name:
            return None
        self._proxy = (
            Proxy.objects.select_related(
                "provider", "api_key_secret", "custom_domain", "user_profile__user", "user_profile__account"
            )
            .filter(user_profile=self.user_profile, name=self.name)
            .first()
        )
        return self._proxy

    def readable_proxy(self) -> Optional[Proxy]:
        """
        Return the Proxy that the user means by the broker's name.

        It is their own, or else the nearest that they may read, ending with the built-in ones. ``describe`` uses it, so
        that users can read the built-in Proxies' manifests.

        :returns: The Proxy, or None if they may read no Proxy of that name.
        """
        if self.proxy:
            return self.proxy
        if not self.user_profile or not self.name:
            return None
        try:
            return resolve_proxy(self.name, self.user_profile)
        except ProxyNotFoundError:
            return None

    def resolve_provider(self, name: str) -> Provider:
        """
        Return the Provider that ``spec.provider`` names: the nearest that the user may read.

        It is the user's own, or else their account's, or else that of the nearest account that shares with theirs,
        ending with the built-in ones. See :func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`.

        :param name: The Provider's name.
        :returns: The Provider.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMBrokerNotFoundError: If the user may read no Provider of that name.
        """
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind)
        provider: Optional[Provider] = resolve_by_name_or_none(
            Provider.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        if provider is None:
            raise SAMBrokerNotFoundError(
                f"spec.provider: Provider {name} not found, or not shared with {self.user_profile}.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return provider

    def resolve_secret(self, name: Optional[str]) -> Optional[Secret]:
        """
        Return the Secret that ``spec.apiKey`` names: the user's own, or else one of their account's.

        A Proxy sends its Secret to a base URL of its owner's choosing. Unlike the Provider, the Secret is therefore
        never found in another account, so that a Proxy cannot send another account's API key, e.g. the platform's. See
        :func:`smarter.apps.core.secret.utils.resolve_secret`, :doc:`ADR-043 </adr/043-name-resolution>`, rule 6, and
        :meth:`~smarter.apps.backoffice.proxy.models.Proxy.may_use_secret`.

        :param name: The Secret's name, or None.
        :returns: The Secret, or None without a name.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMBrokerNotFoundError: If the user may use no Secret of that name.
        """
        if not name:
            return None
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind)
        secret = resolve_secret(name, self.user_profile)
        if secret is None:
            raise SAMBrokerNotFoundError(
                f"spec.apiKey: Secret {name} not found in the account of {self.user_profile}, or not yours to use. A "
                "Proxy may only use its owner's own Secrets, or, for an account administrator, the account's.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return secret

    def resolve_custom_domain(self, name: Optional[str]) -> Optional[CustomDomain]:
        """
        Return the CustomDomain that ``spec.customDomain`` names: the user's own, or else their account's.

        Like the Secret, it must belong to the user's account, so that a Proxy cannot be served on another account's
        domain. See :func:`smarter.apps.backoffice.proxy.custom_domains.resolve_custom_domain`.

        :param name: The CustomDomain's name, or None.
        :returns: The CustomDomain, or None without a name.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMBrokerNotFoundError: If the account has no CustomDomain of that name.
        """
        if not name:
            return None
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind)
        try:
            custom_domain = resolve_custom_domain(name, self.user_profile)
        except ProxyCustomDomainNotFoundError as e:
            raise SAMBrokerNotFoundError(
                f"spec.customDomain: {e}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            ) from e
        return custom_domain

    def resolve_guardrail(self, name: str) -> Guardrail:
        """
        Return a Guardrail that ``spec.guardrails`` names: the nearest that the user may use.

        It is their own, or else their account's, or else that of the nearest account that shares with theirs, ending
        with the built-in Guardrails. See :func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`.

        :param name: The Guardrail's name.
        :returns: The Guardrail.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMBrokerNotFoundError: If the user may use no Guardrail of that name.
        """
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind)
        guardrail: Optional[Guardrail] = resolve_by_name_or_none(
            Guardrail.objects, name, self.user_profile  # type: ignore[arg-type]
        )
        if guardrail is None:
            raise SAMBrokerNotFoundError(
                f"spec.guardrails: Guardrail {name} not found, or not shared with {self.user_profile}.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return guardrail

    def apply_guardrails(self, proxy: Proxy, names: list[str]) -> None:
        """
        Link the Proxy to the Guardrails of spec.guardrails: add those that are missing, and remove the others.

        :param proxy: The Proxy, saved.
        :param names: The Guardrails' names.
        :raises SAMBrokerNotFoundError: if the user may use no Guardrail of one of the names.
        """
        guardrails = [self.resolve_guardrail(name) for name in names]
        wanted_ids = {guardrail.pk for guardrail in guardrails}
        for link in ProxyGuardrails.objects.filter(proxy=proxy).select_related("guardrail"):
            if link.guardrail_id in wanted_ids:  # type: ignore[attr-defined]
                continue
            link.delete()
            logger.debug("detached Guardrail %s from Proxy %s", link.guardrail.name, proxy.name)
        for guardrail in guardrails:
            _, created = ProxyGuardrails.objects.get_or_create(proxy=proxy, guardrail=guardrail)
            if created:
                logger.debug("attached Guardrail %s to Proxy %s", guardrail.name, proxy.name)

    def check_custom_host_is_free(self, proxy: Proxy) -> None:
        """
        Refuse a custom host that another Proxy, or an LLMClient, already has.

        See :func:`smarter.apps.backoffice.proxy.custom_domains.check_custom_host_is_free`.

        :param proxy: The Proxy, before it is saved.
        :raises SAMProxyBrokerError: if the host is taken.
        """
        try:
            check_custom_host_is_free(proxy)
        except ProxyCustomDomainError as e:
            raise SAMProxyBrokerError(
                f"spec.customDomain: {e}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            ) from e

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Return the fields of the Proxy model that the manifest describes, with the resources that it names.

        :returns: The fields, by name.
        :raises SAMBrokerNotReadyError: If the broker has no manifest or no user profile.
        :raises SAMBrokerNotFoundError: If the Provider, Secret or CustomDomain is not found.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"Manifest not loaded for {self.kind} broker.", thing=self.kind)
        spec = self.manifest.spec
        return {
            **super().manifest_to_django_orm(),
            **proxy_spec_to_django_orm(spec),
            "provider": self.resolve_provider(spec.provider),
            "api_key_secret": self.resolve_secret(spec.apiKey),
            "custom_domain": self.resolve_custom_domain(spec.customDomain),
        }

    def django_orm_to_manifest_dict(self, proxy: Optional[Proxy] = None) -> Optional[SmarterDictType]:
        """
        Return a Proxy as a manifest, with its status.

        :param proxy: The Proxy, or None for the user's own.
        :returns: The manifest, or None if there is no Proxy.
        :raises SAMBrokerNotReadyError: If the broker has no account or no user profile.
        """
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.", thing=self.kind
            )
        proxy = proxy or self.proxy
        if not proxy:
            return None
        meta = SAMProxyMetadata(
            name=proxy.name,
            description=proxy.description,
            version=proxy.version,
            tags=proxy.tags_list,
            annotations=proxy.annotations,
        )
        status = SAMProxyStatus(
            accountNumber=required(
                proxy.user_profile.account.account_number, "proxy.user_profile.account.account_number"
            ),
            username=proxy.user_profile.user.username,
            recordLocator=proxy.record_locator,
            created=required(proxy.created_at, "proxy.created_at"),
            modified=required(proxy.updated_at, "proxy.updated_at"),
            url=proxy_url(proxy),
            upstreamUrl=proxy.upstream_base_url or None,
            apiKeySecret=proxy.secret_name,
        )
        model = SAMProxy(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta,
            spec=django_orm_to_proxy_spec(proxy),
            status=status,
        )
        return manifest_json(model)

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """
        Return the broker's name and id, formatted for messages.

        :returns: The name.
        """
        return self.formatted_text(f"{SAMProxyBroker.__name__}[{id(self)}]")

    @property
    def kind(self) -> str:
        """
        Return the broker's kind.

        :returns: ``Proxy``.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMProxy]:
        """
        Return the manifest, built from the manifest data on first use.

        :returns: The manifest, or None if the broker has no manifest data.
        :raises SAMProxyBrokerError: If the broker holds a manifest of another kind.
        :raises pydantic.ValidationError: If the data is invalid.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMProxy):
                raise SAMProxyBrokerError("Cached manifest is not a SAMProxy instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMProxy.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Remove the Proxy, and the lists of the user's Proxies, from the cache."""
        if self.proxy:
            Proxy.get_cached_object(pk=self.proxy.pk, invalidate=True)
        if self.user_profile:
            Proxy.get_cached_objects(user_profile=self.user_profile, invalidate=True)
            invalidate_all_cached_proxies_for_user_profile(self.user_profile)
        return super().cache_invalidations()

    ORMMetaModelClass = Proxy
    """The Django model that holds the resource's name and owner."""

    @property
    def ORMModelClass(self) -> Type[Proxy]:
        """
        Return the broker's Django model.

        :returns: :class:`~smarter.apps.backoffice.proxy.models.Proxy`.
        """
        return Proxy

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example of a Proxy manifest, for Anthropic's Messages API.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMProxyMetadata(
            name="example_anthropic",
            description="Passthrough access to Anthropic's Messages API, with an API key that Smarter keeps.",
            version="1.0.0",
            tags=["example", "anthropic"],
            annotations={"smarter.sh/proxy/documentation": "https://docs.claude.com/en/api/messages"},
        )
        spec = SAMProxySpec(
            provider="anthropic",
            apiKey="anthropic_api_key",
            baseUrl="https://api.anthropic.com/v1/",
            auth=SAMProxySpecAuth(header="x-api-key", scheme=""),
            headers={"anthropic-version": "2023-06-01"},
            allowedPaths=["messages", "messages/count_tokens", "models", "models/*"],
            timeout=120,
            isActive=True,
            journalBodies=True,
            guardrails=["pii_redaction_input", "moderation_output"],
        )
        status = SAMProxyStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
            url=urljoin(smarter_settings.environment_url, "/api/v1/proxy/example_anthropic/"),
            upstreamUrl="https://api.anthropic.com/v1/",
            apiKeySecret="anthropic_api_key",
        )
        model = SAMProxy(apiVersion=self.api_version, kind=self.kind, metadata=meta_data, spec=spec, status=status)
        return self.json_response_ok(command=command, data=manifest_json(model))

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Proxies that the user may read, by name, at most :data:`MAX_RESULTS`.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The command's options: ``name`` returns only the Proxies of that name, and an annotation selector
            only those that match it.
        :returns: The Proxies.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
        :raises SAMProxyBrokerError: If a Proxy cannot be serialized.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        name = self.clean_cli_param(
            param=kwargs.get(SAMMetadataKeys.NAME.value, None),
            param_name="name",
            url=self.smarter_build_absolute_uri(request),
        )
        if self.user_profile is None:
            raise SAMBrokerNotReadyError("user_profile is not set.")
        proxies = Proxy.objects.with_read_permission_for(self.user_profile.user).select_related(  # type: ignore[attr-defined]
            "provider", "api_key_secret", "user_profile__user", "user_profile__account"
        )
        if name:
            proxies = proxies.filter(name=name)
        proxies = self.filter_by_annotation_selector(proxies, kwargs)
        items: list[SmarterDictType] = []
        for proxy in proxies.order_by("name")[:MAX_RESULTS]:
            try:
                items.append(self.to_camel_case(ProxySerializer(proxy).data))
            except Exception as e:
                raise SAMProxyBrokerError(
                    f"Failed to serialize {self.kind} {proxy.name}", thing=self.kind, command=command
                ) from e
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=ProxySerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the user's Proxy from the manifest, with its tags and Guardrails.

        Everything is saved in one transaction, so a failure changes nothing.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command.
        :raises SAMBrokerNotReadyError: If the broker has no manifest or no user.
        :raises SAMBrokerNotFoundError: If a resource that the manifest names is not found.
        :raises SAMProxyBrokerError: If the custom host is taken, or the Proxy cannot be saved.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.ready or not self.manifest:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        data = self.manifest_to_django_orm()
        tags = data.pop("tags", None) or []
        for field in ("id", "created_at", "updated_at"):
            data.pop(field, None)
        with transaction.atomic():
            proxy = self.proxy
            if proxy is None:
                proxy = Proxy(**data)
            else:
                for key, value in data.items():
                    setattr(proxy, key, value)
            self.check_custom_host_is_free(proxy)
            try:
                proxy.save()
                proxy.tags.set(tags)
            except Exception as e:
                raise SAMProxyBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
            self.apply_guardrails(proxy, self.manifest.spec.guardrails or [])
        self._proxy = proxy
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse to prompt a Proxy: its callers use the provider's SDK with the Proxy's url.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never returns.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"Prompt not implemented: call the {self.kind}'s URL with the provider's SDK.",
            thing=self.kind,
            command=command,
        )

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the Proxy that the user means by the name, as a manifest.

        See :meth:`readable_proxy`.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If the user may read no Proxy of that name.
        :raises SAMProxyBrokerError: If the Proxy cannot be converted.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        proxy = self.readable_proxy()
        if not proxy:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict(proxy)
        except Exception as e:
            raise SAMProxyBrokerError(
                f"Failed to describe {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: Proxy) -> SAMDependents:
        """
        Return the resources that depend on a Proxy.

        No other resource refers to a Proxy.

        :param instance: The Proxy.
        :returns: An empty list.
        """
        return []

    @classmethod
    def references(cls, instance: Proxy) -> SAMDependents:
        """
        Return the resources that a Proxy uses.

        :param instance: The Proxy.
        :returns: Its Provider, Secret, CustomDomain and Guardrails.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.provider.models import Provider
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        return [
            (SAMKinds.PROVIDER.value, Provider.objects.filter(pk=instance.provider_id)),  # type: ignore[attr-defined]
            (SAMKinds.SECRET.value, rows_with_pk(Secret.objects, instance.api_key_secret_id)),
            (SAMKinds.CUSTOM_DOMAIN.value, rows_with_pk(CustomDomain.objects, instance.custom_domain_id)),  # type: ignore[attr-defined]
            (
                SAMKinds.GUARDRAIL.value,
                Guardrail.objects.filter(
                    id__in=ProxyGuardrails.objects.filter(proxy_id=instance.pk).values("guardrail_id")
                ),
            ),
        ]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return the resources that depend on the broker's Proxy.

        No other resource refers to a Proxy.

        :returns: An empty list.
        """
        return []

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the user's Proxy.

        Its Provider and Secret stay.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command.
        :raises SAMBrokerNotFoundError: If the user has no Proxy of that name.
        :raises SAMProxyBrokerError: If the Proxy cannot be deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        proxy = self.proxy
        if self.name is None or not proxy:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.cache_invalidations()
            proxy.delete()
            self._proxy = None
        except Exception as e:
            raise SAMProxyBrokerError(
                f"Failed to delete {self.kind} {self.name}: {e}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse to deploy a Proxy: it works as soon as it is applied.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never returns.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"Deploy not implemented: a {self.kind} works as soon as it is applied.",
            thing=self.kind,
            command=command,
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse to undeploy a Proxy: ``spec.isActive`` set to false turns it off.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never returns.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"Undeploy not implemented: set the {self.kind}'s spec.isActive to false.",
            thing=self.kind,
            command=command,
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse to return the logs of a Proxy, which has none.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never returns.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError(message="Logs not implemented", thing=self.kind, command=command)


__all__ = [
    "SAMProxyBroker",
    "SAMProxyBrokerError",
    "django_orm_to_proxy_spec",
    "guardrail_names",
    "proxy_spec_to_django_orm",
    "proxy_url",
]
