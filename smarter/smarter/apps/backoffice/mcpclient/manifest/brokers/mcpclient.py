# pylint: disable=W0718,C0302,R0904
"""
The broker of the MCPClient kind.

:class:`SAMMCPClientBroker` runs the cli's commands on MCPClients, and converts between their manifests
(:class:`~smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.model.SAMMCPClient`) and the Django model
(:class:`~smarter.apps.backoffice.mcpclient.models.MCPClient`). See :mod:`smarter.apps.core.manifest.broker` for how
brokers work.
"""

import datetime
from typing import List, Optional, Type

from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest
from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.backoffice.mcpclient.caching import (
    invalidate_all_cached_mcpclients_for_user_profile,
    invalidate_cached_catalog,
)
from smarter.apps.backoffice.mcpclient.manifest.enum import (
    SAMMCPClientAuthType,
    SAMMCPClientTransport,
)
from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.metadata import (
    SAMMCPClientMetadata,
)
from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.model import (
    SAMMCPClient,
)
from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.spec import (
    SAMMCPClientOAuthConfig,
    SAMMCPClientSpec,
    SAMMCPClientSpecConfig,
)
from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.status import (
    SAMMCPClientStatus,
)
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.serializers import MCPClientSerializer
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    AbstractBroker,
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
    rows_that_find,
)
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.utils import resolve_secret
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
    __name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)

MAX_RESULTS = 1000
"""The most MCPClients that the ``get`` command returns."""

CONFIG_FIELDS = {
    # manifest spec.config field: Django ORM MCPClient field
    "transport": "transport",
    "endpointUrl": "endpoint_url",
    "headers": "headers",
    "timeout": "timeout",
    "authType": "auth_type",
    "apiKeyHeader": "api_key_header",
    "allowedTools": "allowed_tools",
    "allowedResources": "allowed_resources",
    "includeInstructions": "include_instructions",
    "pinTools": "pin_tools",
    "requireConfirmation": "require_confirmation",
    "requireApproval": "require_approval",
    "confirmDestructive": "confirm_destructive",
    "sendUserId": "send_user_id",
    "cacheTtl": "cache_ttl",
    "isActive": "is_active",
    "priority": "priority",
}
"""The spec.config fields, other than credentials, and their Django ORM fields."""


class SAMMCPClientBrokerError(SAMBrokerError):
    """An MCPClient manifest could not be applied, described, listed or deleted."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter API MCPClient Manifest Broker Error"


class SAMMCPClientBroker(AbstractBroker[MCPClient, MCPClient]):
    """
    Broker for :py:class:`SAM <smarter.apps.core.manifest.models.AbstractSAMMetadataBase>` MCPClient manifests.

    The broker converts between MCPClient manifests and the
    :class:`~smarter.apps.backoffice.mcpclient.models.MCPClient` Django ORM model, and implements the
    ``smarter`` CLI commands for MCPClients: ``apply``, ``describe``, ``get``, ``delete``
    and ``example_manifest``. MCPClients are not deployed, so ``deploy`` and ``undeploy``
    are not implemented.

    ``spec.config.credentials`` is the name of a Smarter Secret, which must belong to, or
    be shared with, the manifest's owner. It is stored as a foreign key, and rendered as
    the Secret's name, never its value.
    """

    _manifest: Optional[SAMMCPClient] = None
    _pydantic_model: Type[SAMMCPClient] = SAMMCPClient
    _mcpclient: Optional[MCPClient] = None
    _name: Optional[str] = None
    _ready: bool = False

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
    def SerializerClass(self) -> Type[ModelSerializer]:
        """Return the serializer of the rows that :meth:`get` lists."""
        return MCPClientSerializer

    @property
    def ready(self) -> bool:
        """
        Return whether the broker can run a command: whether it has a manifest, or an account.

        The first time that it is ready, it sends the ``broker_ready`` signal.

        :returns: True if the broker is ready.
        """
        if self._ready:
            return self._ready
        if not super().ready:
            logger.debug("AbstractBroker is not ready for %s", self.kind)
            return False
        if self.manifest is not None or self.account is not None:
            self._ready = True
            self.send_broker_ready(broker_ready)
        return self._ready

    @property
    def mcpclient(self) -> Optional[MCPClient]:
        """
        Return the user's MCPClient with the broker's name, if it exists.

        It never creates an MCPClient. :meth:`apply` does that.

        :returns: The MCPClient, or None.
        """
        if self._mcpclient:
            return self._mcpclient
        if not self.user_profile or not self.name:
            return None
        self._mcpclient = (
            MCPClient.objects.select_related("credentials", "user_profile__user", "user_profile__account")
            .filter(user_profile=self.user_profile, name=self.name)
            .first()
        )
        return self._mcpclient

    def resolve_secret(self, name: Optional[str]) -> Optional[Secret]:
        """
        Return the Secret named ``name`` that the broker's user may send to the MCP server.

        Their own, else one of their account's that they may manage, never another account's: see
        :func:`smarter.apps.core.secret.utils.resolve_secret`.

        :param name: The name of the Secret, or ``None``.
        :returns: The Secret, or ``None`` if ``name`` is ``None``.
        :raises SAMBrokerNotFoundError: If the user may use no Secret by that name.
        :raises SAMBrokerNotReadyError: If the user profile is not set.
        """
        if not name:
            return None
        if not self.user_profile:
            raise SAMBrokerNotReadyError("user_profile is not set.", thing=self.kind)
        secret = resolve_secret(name, self.user_profile)
        if secret is None:
            raise SAMBrokerNotFoundError(
                f"Secret {name} not found in the account of {self.user_profile}, or not yours to use.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return secret

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into a dict of the MCPClient's Django model fields.

        The ``credentials`` Secret name is resolved to the Secret. The fields are mapped explicitly, rather than by
        converting camelCase to snake_case, so that the keys of ``headers`` are preserved.

        :returns: The fields, including those of the metadata.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded.
        :raises SAMBrokerNotFoundError: If the credentials Secret is not found.
        """
        if not self.manifest:
            raise SAMBrokerNotReadyError(
                f"Manifest not loaded for {self.kind} broker. Cannot convert to Django ORM.", thing=self.kind
            )
        metadata = super().manifest_to_django_orm()
        config = self.manifest.spec.config
        retval = {**metadata}
        for manifest_field, orm_field in CONFIG_FIELDS.items():
            retval[orm_field] = getattr(config, manifest_field)
        retval["credentials"] = self.resolve_secret(config.credentials)
        retval["oauth"] = self.oauth_field(config.oauth)
        return retval

    def oauth_field(self, config: Optional[SAMMCPClientOAuthConfig]) -> SmarterDictType:
        """
        Return the MCPClient's ``oauth`` field for the manifest's ``spec.config.oauth``.

        What an earlier authorization learned is kept while the settings stay the same. New settings, e.g. another
        client id, need another authorization.

        :param config: The manifest's OAuth settings, if any.
        :returns: The field's value: see :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiOAuth`.
        """
        # pylint: disable=C0415
        from smarter.apps.backoffice.mcpclient.contract.models import (
            MCPClientApiOAuth,
            MCPClientApiOAuthConfig,
        )

        settings = MCPClientApiOAuthConfig()
        if config is not None:
            settings = MCPClientApiOAuthConfig(
                scope=config.scope, client_id=config.clientId, client_secret=config.clientSecret
            )
        oauth = MCPClientApiOAuth(config=settings)
        mcpclient = self.mcpclient
        if mcpclient is not None:
            previous = MCPClientApiOAuth.of(mcpclient)
            if previous.config == settings:
                oauth.server = previous.server
        retval = oauth.model_dump(mode="json")
        return retval

    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert the MCPClient into a manifest dict.

        ``credentials`` is rendered as the Secret's name, never its value. The status reports the result of the last
        connection to the MCP server.

        :returns: The manifest, as a dict, or None if the MCPClient does not exist.
        :raises SAMBrokerNotReadyError: If the broker has no account or user profile.
        """
        if not self.account or not self.user_profile:
            raise SAMBrokerNotReadyError(
                f"Account and user profile are required to describe a {self.kind}.",
                thing=self.kind,
            )
        mcpclient = self.mcpclient
        if not mcpclient:
            return None
        config_data = {
            manifest_field: getattr(mcpclient, orm_field) for manifest_field, orm_field in CONFIG_FIELDS.items()
        }
        config_data["transport"] = config_data["transport"] or SAMMCPClientTransport.HTTP.value
        config_data["headers"] = config_data["headers"] or {}
        config_data["allowedTools"] = config_data["allowedTools"] or []
        config_data["allowedResources"] = config_data["allowedResources"] or []
        config_data["requireConfirmation"] = config_data["requireConfirmation"] or []
        config_data["requireApproval"] = config_data["requireApproval"] or []
        config_data["authType"] = config_data["authType"] or SAMMCPClientAuthType.NONE.value
        config_data["credentials"] = mcpclient.credential_name
        config_data["oauth"] = self.oauth_manifest(mcpclient)
        meta = SAMMCPClientMetadata(
            name=mcpclient.name,
            description=mcpclient.description,
            version=mcpclient.version,
            tags=mcpclient.tags_list,
            annotations=mcpclient.annotations,
        )
        spec = SAMMCPClientSpec(
            sharing=mcpclient.sharing,  # type: ignore[arg-type]
            config=SAMMCPClientSpecConfig(**config_data),
        )
        status = SAMMCPClientStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            username=self.user_profile.user.username,
            recordLocator=mcpclient.record_locator,
            created=required(mcpclient.created_at, "mcpclient.created_at"),
            modified=required(mcpclient.updated_at, "mcpclient.updated_at"),
            connectionStatus=mcpclient.status,
            protocolVersion=mcpclient.protocol_version,
            serverName=mcpclient.server_name,
            serverVersion=mcpclient.server_version,
            lastConnected=mcpclient.last_connected_at,
            lastError=mcpclient.last_error,
            tools=mcpclient.tools or [],
        )
        model = SAMMCPClient(apiVersion=self.api_version, kind=self.kind, metadata=meta, spec=spec, status=status)
        return model.model_dump()

    @staticmethod
    def oauth_manifest(mcpclient: MCPClient) -> Optional[SAMMCPClientOAuthConfig]:
        """
        Return the manifest's ``spec.config.oauth`` for an MCPClient's OAuth settings.

        :param mcpclient: The MCPClient.
        :returns: The settings, or None if the MCPClient has none.
        """
        # pylint: disable=C0415
        from smarter.apps.backoffice.mcpclient.contract.models import MCPClientApiOAuth

        settings = MCPClientApiOAuth.of(mcpclient).config
        if settings.scope is None and settings.client_id is None and settings.client_secret is None:
            return None
        retval = SAMMCPClientOAuthConfig(
            scope=settings.scope, clientId=settings.client_id, clientSecret=settings.client_secret
        )
        return retval

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """Return the class name, formatted for the log."""
        class_name = f"{SAMMCPClientBroker.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def kind(self) -> str:
        """Return the manifest kind, ``MCPClient``."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMMCPClient]:
        """
        Return the manifest, as a Pydantic model, which is validated the first time.

        :returns: The manifest, or None if the broker was given no manifest data.
        :raises SAMMCPClientBrokerError: If the cached manifest is not an MCPClient's.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMMCPClient):
                raise SAMMCPClientBrokerError("Cached manifest is not a SAMMCPClient instance", thing=self.kind)
            return self._manifest
        if self.manifest_data is not None:
            self._manifest = SAMMCPClient.model_validate(self.manifest_sections)
        return self._manifest

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Invalidate the cached MCPClient, the user's cached MCPClient lists, and the MCPClient's catalog."""
        if self.mcpclient:
            MCPClient.get_cached_object(pk=self.mcpclient.id, invalidate=True)  # type: ignore[attr-defined]
            invalidate_cached_catalog(self.mcpclient)
        if self.user_profile:
            MCPClient.get_cached_objects(user_profile=self.user_profile, invalidate=True)
            invalidate_all_cached_mcpclients_for_user_profile(self.user_profile)
        return super().cache_invalidations()

    ORMMetaModelClass = MCPClient
    """The Django ORM model that holds the resource's name and owner: :class:`MCPClient`."""

    @property
    def ORMModelClass(self) -> Type[MCPClient]:
        """Return the Django model of the kind, :class:`~smarter.apps.backoffice.mcpclient.models.MCPClient`."""
        return MCPClient

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest, for GitHub's MCP server.

        :param request: The request.
        :returns: The journaled response, with the manifest.
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        meta_data = SAMMCPClientMetadata(
            name="example_mcpclient",
            description="An example MCPClient, for GitHub's MCP server. It offers the LLM the server's read-only tools.",
            version="1.0.0",
            tags=["example", "github"],
            annotations={"smarter.sh/mcpclient/documentation": "https://github.com/github/github-mcp-server"},
        )
        config = SAMMCPClientSpecConfig(
            transport=SAMMCPClientTransport.HTTP.value,
            endpointUrl="https://api.githubcopilot.com/mcp/",
            headers={"X-MCP-Toolsets": "repos,issues,pull_requests"},
            timeout=30,
            authType=SAMMCPClientAuthType.BEARER_TOKEN.value,
            credentials="github_personal_access_token",
            allowedTools=["get_*", "list_*", "search_*"],
            allowedResources=[],
            includeInstructions=True,
            pinTools=True,
            requireConfirmation=[],
            requireApproval=[],
            confirmDestructive=True,
            sendUserId=False,
            cacheTtl=3600,
            isActive=True,
            priority=100,
        )
        status = SAMMCPClientStatus(
            accountNumber=required(
                smarter_cached_objects.smarter_account.account_number, "smarter_account.account_number"
            ),
            username=smarter_cached_objects.smarter_admin.username,
            recordLocator="abc123def456",
            created=datetime.datetime.now(),
            modified=datetime.datetime.now(),
        )
        model = SAMMCPClient(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=meta_data,
            spec=SAMMCPClientSpec(config=config),
            status=status,
        )
        return self.json_response_ok(command=command, data=model.model_dump())

    def get(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the MCPClients that the user may read, ordered by name, at most ``MAX_RESULTS``.

        :param request: The request.
        :param kwargs: The command's options: ``name`` returns only the MCPClients of that name, and an annotation
            selector those that it matches.
        :returns: The journaled response, with the column titles and the MCPClients.
        :raises SAMBrokerNotReadyError: If the user profile is not set.
        :raises SAMMCPClientBrokerError: If an MCPClient can't be serialized.
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        items: list[SmarterDictType] = []
        name = kwargs.get(SAMMetadataKeys.NAME.value, None)
        name = self.clean_cli_param(param=name, param_name="name", url=self.smarter_build_absolute_uri(request))

        if self.user_profile is None:
            raise SAMBrokerNotReadyError("user_profile is not set.")

        mcpclients = MCPClient.objects.with_read_permission_for(self.user_profile.user)  # type: ignore[attr-defined]
        if name:
            mcpclients = mcpclients.filter(name=name)
        mcpclients = self.filter_by_annotation_selector(mcpclients, kwargs)
        mcpclients = mcpclients.order_by("name")[:MAX_RESULTS]

        for mcpclient in mcpclients:
            try:
                items.append(self.to_camel_case(MCPClientSerializer(mcpclient).data))
            except Exception as e:
                raise SAMMCPClientBrokerError(
                    f"Failed to serialize {self.kind} {mcpclient.name}", thing=self.kind, command=command
                ) from e
        data: SmarterDictType = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: self.get_model_titles(serializer=MCPClientSerializer()),
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the MCPClient from the manifest.

        An MCPClient that the manifest doesn't change is not saved. Saving it queues
        :func:`~smarter.apps.backoffice.mcpclient.tasks.refresh.refresh_mcpclient`, which connects to the MCP server and
        records the result in the MCPClient's status.

        The tags are set after the MCPClient is saved, because a ``TaggableManager`` is not a field of the row.

        :param request: The request.
        :returns: The journaled response, with what changed.
        :raises SAMBrokerNotReadyError: If the broker is not ready, or has no manifest.
        :raises SAMMCPClientBrokerError: If the MCPClient can't be saved.
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        if not self.ready:
            raise SAMBrokerNotReadyError(
                f"{self.kind} {self.name} broker is not ready", thing=self.kind, command=command
            )
        if not self.manifest:
            raise SAMBrokerNotReadyError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

        data = self.manifest_to_django_orm()
        tags = data.pop("tags", None) or []
        for field in ("id", "created_at", "updated_at"):
            data.pop(field, None)
        with transaction.atomic():
            mcpclient = self.mcpclient
            if mcpclient is None:
                mcpclient = MCPClient(**data)
                changed = True
            else:
                if mcpclient.user_profile != self.user_profile:
                    raise SAMMCPClientBrokerError(
                        f"User profile mismatch for {self.kind} {self.manifest.metadata.name}",
                        thing=self.kind,
                        command=command,
                    )
                changed = bool(self.assign_changed_fields(mcpclient, data))
            changed = changed or self.tags_changed(mcpclient, tags)
            try:
                # an unchanged mcpclient is not saved again: see assign_changed_fields().
                if changed:
                    mcpclient.save()
                    mcpclient.tags.set(tags)
            except Exception as e:
                logger.error(
                    "failed to save %s %s: %s",
                    self.kind,
                    self.manifest.metadata.name,
                    e,
                    exc_info=True,
                )
                raise SAMMCPClientBrokerError(
                    f"Failed to apply {self.kind} {self.manifest.metadata.name}: {e}", thing=self.kind, command=command
                ) from e
        self._mcpclient = mcpclient
        if changed:
            self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command, which MCPClients don't have.

        :param request: The request.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the MCPClient as a manifest, with its status.

        :param request: The request.
        :returns: The journaled response, with the manifest.
        :raises SAMBrokerNotReadyError: If the broker has no name.
        :raises SAMBrokerNotFoundError: If the user may read no MCPClient of that name.
        :raises SAMMCPClientBrokerError: If the MCPClient can't be converted to a manifest.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        if self.name is None:
            raise SAMBrokerNotReadyError(f"{self.kind} name property is not set.", thing=self.kind, command=command)
        self._mcpclient = self.readable_by_name(MCPClient, self.mcpclient)  # type: ignore[assignment]
        if not self._mcpclient:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        try:
            data = self.django_orm_to_manifest_dict()
        except Exception as e:
            raise SAMMCPClientBrokerError(
                f"Failed to describe {self.kind} {self.name}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data=data)

    @classmethod
    def dependents(cls, instance: MCPClient) -> SAMDependents:
        """
        Return the LLMClients that use an MCPClient, and the Catalogs that are loaded from it.

        :param instance: The MCPClient.
        :returns: The LLMClients that list the MCPClient in their ``spec.mcpClients``, and the Catalogs whose
            ``spec.source.mcpClient`` finds it.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.frontoffice.catalog.models import Catalog
        from smarter.apps.frontoffice.catalog.sources import source_mcpclient
        from smarter.apps.frontoffice.llmclient.models import (
            LLMClient,
            LLMClientMCPClients,
        )

        llmclients = LLMClient.objects.filter(
            id__in=LLMClientMCPClients.objects.filter(mcpclient=instance).values("llmclient_id")
        )
        named = Catalog.objects.filter(source__mcpClient__iexact=instance.name)
        catalogs = rows_that_find(named, instance, source_mcpclient)
        return [(SAMKinds.LLM_CLIENT.value, llmclients), (SAMKinds.CATALOG.value, catalogs)]

    @classmethod
    def references(cls, instance: MCPClient) -> SAMDependents:
        """
        Return the resources that an MCPClient uses: the Secrets of its credentials, tokens and OAuth client.

        The OAuth client's Secret is the one that the manifest's ``spec.config.oauth.clientSecret`` names, and the one
        that Smarter signs in with once the MCPClient is authorized, which are usually the same.

        :param instance: The MCPClient.
        :returns: Its Secrets.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        oauth = instance.oauth or {}
        names = []
        for part in ("config", "server"):
            settings = oauth.get(part) or {}
            name = settings.get("clientSecret")
            if name:
                names.append(name)
        is_credentials = Q(pk__in=[instance.credentials_id, instance.oauth_refresh_token_id])
        is_client_secret = Q(user_profile_id=instance.user_profile_id, name__in=names)
        return [(SAMKinds.SECRET.value, Secret.objects.filter(is_credentials | is_client_secret))]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return brokers for the resources that use this MCPClient.

        :returns: A broker for each of its :meth:`dependents`.
        """
        return self.dependency_brokers_for(self.mcpclient)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the MCPClient, unless another resource uses it.

        :param request: The request.
        :returns: The journaled response, with no data.
        :raises SAMBrokerNotFoundError: If the MCPClient does not exist.
        :raises SAMMCPClientBrokerError: If it can't be deleted.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        if self.name is None or not self.mcpclient:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        self.verify_no_dependencies(command)
        try:
            self.cache_invalidations()
            self.mcpclient.delete()
            self._mcpclient = None
        except Exception as e:
            raise SAMMCPClientBrokerError(
                f"Failed to delete {self.kind} {self.name}", thing=self.kind, command=command
            ) from e
        return self.json_response_ok(command=command, data={})

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``deploy`` command, because MCPClients are not deployed.

        :param request: The request.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} deploy() is not implemented.", thing=self.kind, command=command
        )

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command, because MCPClients are not deployed.

        :param request: The request.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(
            message=f"{self.kind} {self.name} undeploy() is not implemented.", thing=self.kind, command=command
        )

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a ``logs`` response whose logs are empty: MCPClients keep no logs.

        :param request: The request.
        :returns: The response, with empty logs.
        """
        return self.json_response_logs()
