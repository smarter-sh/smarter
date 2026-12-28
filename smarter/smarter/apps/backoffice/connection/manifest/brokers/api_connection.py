# pylint: disable=W0718,C0302
"""
The broker of the kind ApiConnection, which executes the cli's commands for the addresses and credentials of web APIs.

:class:`SAMApiConnectionBroker` is registered for the kind by
:class:`~smarter.apps.backoffice.connection.apps.ConnectionConfig`. The cli api creates it for each command, and other
brokers create it to inspect the ApiConnections that their resources use.

It converts between the manifest,
:class:`~smarter.apps.backoffice.connection.manifest.models.api_connection.model.SAMApiConnection`, and the Django
model, :class:`~smarter.apps.backoffice.connection.models.ApiConnection`. The two differ in the spelling of the fields,
and in that a manifest refers to a Secret by name where the model has a foreign key.
"""

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional, Type

from smarter.apps.backoffice.connection.manifest.models.api_connection.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.connection.manifest.models.api_connection.enum import (
    AuthMethods,
)
from smarter.apps.backoffice.connection.manifest.models.api_connection.model import (
    SAMApiConnection,
)
from smarter.apps.backoffice.connection.manifest.models.api_connection.spec import (
    ApiConnection as PydanticApiConnection,
)
from smarter.apps.backoffice.connection.manifest.models.api_connection.spec import (
    SAMApiConnectionSpec,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.metadata import (
    SAMConnectionCommonMetadata,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.status import (
    SAMConnectionCommonStatus,
)
from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.connection.serializers import ApiConnectionSerializer
from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMApiConnectionSpecConnectionKeys,
)
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
from smarter.apps.core.secret.models import Secret
from smarter.common.utils import to_snake_case
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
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
from smarter.lib.typing import SmarterDictType

from . import SAMConnectionBrokerError
from .connection_base import SAMConnectionBaseBroker

if TYPE_CHECKING:
    from django.http import HttpRequest


logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.CONNECTION_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)


class SAMApiConnectionBroker(SAMConnectionBaseBroker[ApiConnection]):
    """
    Execute the cli's commands for an ApiConnection, and convert between its manifest and its Django model.

    The commands ``apply``, ``get``, ``describe``, ``delete`` and ``manifest`` are supported. An ApiConnection can't be
    deployed or prompted, and has no log of its own.

    The manifest comes from the request if it contains one, as for ``apply``, and is otherwise built from the
    ApiConnection in the database, as for ``describe``. In both, ``apiKey`` and ``proxyPassword`` are the names of
    Secrets. The broker resolves the names to Secrets, and never returns their values.

    .. code-block:: python

        broker = SAMApiConnectionBroker(request, name="weather_api", kind="ApiConnection")
        broker.connection.base_url  # "https://api.example.com"

    .. warning::

        :attr:`connection` isn't a plain lookup. If the manifest has been read and the user has no ApiConnection of that
        name, it creates one.
    """

    def __init__(self, *args, **kwargs) -> None:
        """
        Create a broker, and log whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: The keyword arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    # override the base abstract manifest model with the ApiConnection model
    _manifest: Optional[SAMApiConnection] = None
    """The manifest that the broker has read or built, or None.

    Read :attr:`manifest` instead.
    """

    _pydantic_model: Type[SAMApiConnection] = SAMApiConnection
    """The Pydantic model of the manifest."""

    _connection: Optional[ApiConnection] = None
    """The ApiConnection that the broker has found or created, or None.

    Read :attr:`connection` instead.
    """

    _api_key_secret: Optional[Secret] = None
    """The Secret that :attr:`api_key_secret` has found, or None."""

    _proxy_password_secret: Optional[Secret] = None
    """The Secret that :attr:`proxy_password_secret` has found, or None."""

    def connection_init(self) -> None:
        """
        Forget the manifest, the ApiConnection and its Secrets, so that the broker can be used for another one.

        :meth:`get` calls it for each ApiConnection that it returns.
        """
        super().connection_init()
        self._manifest = None
        self._connection = None
        self._api_key_secret = None
        self._proxy_password_secret = None

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def SerializerClass(self) -> Type[ApiConnectionSerializer]:
        """
        Return the serializer with which :meth:`get` serializes each ApiConnection.

        :returns: :class:`~smarter.apps.backoffice.connection.serializers.ApiConnectionSerializer`.
        """
        return ApiConnectionSerializer

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name and the instance's id, formatted for the log.

        :returns: The formatted class name.
        """
        return self.formatted_text(f"{SAMApiConnectionBroker.__name__}[{id(self)}]")

    ORMMetaModelClass = ApiConnection
    """The Django model that holds the resource's name and owner, which is :class:`ApiConnection` itself."""

    @property
    def ORMModelClass(self) -> Type[ApiConnection]:
        """
        Return the Django model that stores the resource.

        :returns: :class:`~smarter.apps.backoffice.connection.models.ApiConnection`.
        """
        return ApiConnection

    @property
    def SAMModelClass(self) -> Type[SAMApiConnection]:
        """
        Return the Pydantic model of the manifest.

        :returns: :class:`~smarter.apps.backoffice.connection.manifest.models.api_connection.model.SAMApiConnection`.
        """
        return SAMApiConnection

    @property
    def kind(self) -> str:
        """
        Return the SAM kind that the broker manages.

        :returns: ``ApiConnection``.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMApiConnection]:
        """
        Return the manifest, from the request or, if the request has none, built from the ApiConnection in the database.

        A manifest that is built from the database contains the names of the Secrets, never their values, so that it can
        be applied again.

        :returns: The manifest, or None if there is neither a manifest in the request nor an ApiConnection.
        :raises SAMBrokerNotReadyError: If the ApiConnection lacks data that a manifest needs, e.g. a timeout.
        :raises SAMConnectionBrokerError: If the broker holds a manifest of another kind.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMApiConnection):
                raise SAMConnectionBrokerError(
                    message=f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                )
            return self._manifest

        # 1.) prioritize the client's manifest data if available. if it was provided
        #     in the request body then this is the authoritative source.
        if self.manifest_data is not None:
            sections = self.manifest_sections
            sections[SAMKeys.STATUS.value] = self.manifest_status or None
            self._manifest = SAMApiConnection.model_validate(sections)
            logger.debug("initialized manifest from manifest data")
        # 2.) next, (and only if there is no manifest data) try to initialize
        #     from existing ApiConnection model if available
        elif self.connection:
            metadata = self.sam_connection_metadata()
            if not metadata:
                raise SAMBrokerNotReadyError(
                    f"Metadata could not be built for account {self.account}. Cannot build manifest.",
                    thing=self.kind,
                )
            if self.connection.auth_method is None or self.connection.timeout is None:
                raise SAMBrokerNotReadyError(
                    f"{self.kind} {self.connection.name} has no auth method or timeout. Cannot build manifest.",
                    thing=self.kind,
                )
            connection = PydanticApiConnection(
                baseUrl=self.connection.base_url,
                # the Secrets' names, as a manifest gives them, never their values: this manifest is
                # what describe returns, and what apply reads back.
                apiKey=self.connection.api_key.name if self.connection.api_key else None,
                authMethod=self.connection.auth_method,
                timeout=self.connection.timeout,
                proxyProtocol=self.connection.proxy_protocol,
                proxyHost=self.connection.proxy_host,
                proxyPort=self.connection.proxy_port,
                proxyUsername=self.connection.proxy_username,
                proxyPassword=self.connection.proxy_password.name if self.connection.proxy_password else None,
            )
            spec = SAMApiConnectionSpec(
                sharing=self.connection.sharing,  # type: ignore[arg-type]
                connection=connection,
            )
            admin = get_cached_admin_user_for_account(account=self.account)  # type: ignore
            if not admin:
                raise SAMBrokerNotReadyError(
                    f"Admin user not found for account {self.account}. Cannot build manifest.",
                    thing=self.kind,
                )
            status = self.sam_connection_status()

            self._manifest = SAMApiConnection(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=metadata,
                spec=spec,
                status=status,
            )
            return self._manifest
        else:
            logger.debug(
                "could not initialize the %s manifest: there is no manifest data or connection.",
                self.kind,
            )
        if not self._manifest:
            logger.debug("could not be initialized")
        return self._manifest

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest to the field values of an ApiConnection.

        The keys are in snake_case. ``api_key`` and ``proxy_password`` are still the names of Secrets, so the result
        can't be passed to the Django model as it is: :meth:`apply` replaces them by :attr:`api_key_secret` and
        :attr:`proxy_password_secret`.

        :returns: The field values, by field name.
        :raises SAMConnectionBrokerError: If there is no manifest, or no user profile.
        """
        metadata = super().manifest_to_django_orm()
        config_dump = self.manifest.spec.connection.model_dump() if self.manifest and self.manifest.spec else None
        if not isinstance(config_dump, dict):
            raise SAMConnectionBrokerError(
                f"Manifest spec.connection is not a dict: {type(config_dump)}",
                thing=self.kind,
            )

        config_dump = self.to_snake_case(config_dump)
        if not isinstance(config_dump, dict):
            config_dump = json.loads(json.dumps(config_dump))
        config_dump[SAMMetadataKeys.NAME.value] = (
            self.manifest.metadata.name if self.manifest and self.manifest.metadata else None
        )
        config_dump[SAMMetadataKeys.DESCRIPTION.value] = (
            self.manifest.metadata.description if self.manifest and self.manifest.metadata else None
        )
        config_dump[SAMMetadataKeys.VERSION.value] = (
            self.manifest.metadata.version if self.manifest and self.manifest.metadata else None
        )
        config_dump[SAMKeys.KIND.value] = self.kind

        if not self.user_profile:
            raise SAMConnectionBrokerError(
                "User profile is not set. Cannot retrieve or create secrets.",
                thing=self.kind,
            )

        # spec.connection's apiKey and proxyPassword are the names of Secrets, which apply() and
        # connection resolve with api_key_secret and proxy_password_secret.
        return {**metadata, **config_dump}

    @property
    def api_key_secret(self) -> Optional[Secret]:
        """
        Return the Secret that ``spec.connection.apiKey`` names, if the user may read it.

        An ApiConnection need not have an api key. If a Secret is named but not found, a warning is logged.

        :returns: The Secret, or None if none is named or found.
        """
        if self._api_key_secret:
            return self._api_key_secret
        name = None
        try:
            if self.manifest and self.manifest.spec:
                name = self.manifest.spec.connection.apiKey
            elif self.connection and self.connection.api_key:
                name = self.connection.api_key.name
            if not name:
                # an ApiConnection need not have an api key, e.g. with authMethod none.
                return None
            if self.user_profile:
                self._api_key_secret = (
                    Secret.objects.filter(name=name).with_read_permission_for(self.user_profile.user).first()
                )
            if not self._api_key_secret:
                raise Secret.DoesNotExist()
            return self._api_key_secret
        except Secret.DoesNotExist:
            logger.warning(
                "api_key Secret %s not found for account %s",
                name or "(name is missing)",
                self.account,
            )
        return None

    @property
    def proxy_password_secret(self) -> Optional[Secret]:
        """
        Return the Secret that ``spec.connection.proxyPassword`` names, if the user may read it.

        If a Secret is named but not found, a warning is logged.

        :returns: The Secret, or None if none is named or found.
        """
        if self._proxy_password_secret:
            return self._proxy_password_secret
        name = None
        try:
            if self.manifest and self.manifest.spec:
                name = self.manifest.spec.connection.proxyPassword
            elif self.connection and self.connection.proxy_password:
                name = self.connection.proxy_password.name
            if not name:
                # a connection need not use a proxy.
                return None
            if self.user_profile:
                self._proxy_password_secret = (
                    Secret.objects.filter(name=name).with_read_permission_for(self.user_profile.user).first()
                )
            if not self._proxy_password_secret:
                raise Secret.DoesNotExist()
            return self._proxy_password_secret
        except Secret.DoesNotExist:
            logger.warning(
                "proxy password Secret %s not found for account %s",
                name or "(name is missing)",
                self.account,
            )
        return None

    @property
    def connection(self) -> Optional[ApiConnection]:
        """
        Return the ApiConnection with the broker's name that the user may read, and create it if there is none.

        It is created only if the manifest has already been read, as :meth:`apply` does. The new ApiConnection belongs
        to the broker's user profile.

        :returns: The ApiConnection, or None if there is none and no manifest to create it from.
        :raises SAMConnectionBrokerError: If the manifest's settings can't be converted.
        """
        if self._connection:
            return self._connection

        name = str(self.to_snake_case(self.name))  # type: ignore
        if not name:
            logger.warning(
                "name is missing. Cannot retrieve or create ApiConnection.",
            )
            return None
        self._connection = ApiConnection.objects.filter(name=name).with_read_permission_for(user=self.user).first()  # type: ignore
        if self._connection:
            logger.debug(
                "%s found for %s",
                self._connection.name,
                self._connection.user_profile,
            )
            return self._connection

        if not self._connection:
            if self._manifest:
                model_dump = (
                    self._manifest.spec.connection.model_dump() if self._manifest and self._manifest.spec else None
                )
                model_dump = self.to_snake_case(model_dump) if isinstance(model_dump, dict) else model_dump
                if not isinstance(model_dump, dict):
                    raise SAMConnectionBrokerError(
                        f"Manifest spec.connection is not a dict: {type(model_dump)}",
                        thing=self.kind,
                    )
                # model_dump[SAMMetadataKeys.ACCOUNT.value] = self.account
                model_dump[SAMMetadataKeys.NAME.value] = (
                    self.manifest.metadata.name if self.manifest and self.manifest.metadata else None
                )
                model_dump[SAMMetadataKeys.VERSION.value] = (
                    self.manifest.metadata.version if self.manifest and self.manifest.metadata else None
                )
                model_dump[SAMMetadataKeys.DESCRIPTION.value] = (
                    self.manifest.metadata.description if self.manifest and self.manifest.metadata else None
                )
                model_dump[SAMKeys.KIND.value] = self.kind
                model_dump["api_key"] = self.api_key_secret
                model_dump["proxy_password"] = self.proxy_password_secret
                model_dump["user_profile"] = self.user_profile
                self._connection = ApiConnection(**model_dump)
                self._connection.save()
                self._created = True
                logger.info(
                    "created ApiConnection %s for account %s",
                    self.name or "(name is missing)",
                    self.account or "(account is missing)",
                )
            else:
                logger.error(
                    "ApiConnection %s not found for account %s",
                    self.name or "(name is missing)",
                    self.account or "(account is missing)",
                )
        if not self._connection:
            logger.warning(
                "could not retrieve or create ApiConnection %s for account %s",
                self.name or "(name is missing)",
                self.user_profile or "(user profile is missing)",
            )
        return self._connection

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest, for the cli's ``manifest`` command.

        The example sets every field. It is built with the Pydantic models, so it is always valid.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A response that contains the manifest.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.get.__name__)

        metadata = SAMConnectionCommonMetadata(
            name="example_connection",
            description=f"Example {self.kind} using any of the following authentication methods: {AuthMethods.all()}",
            version="0.1.0",
            tags=["example", "api", "connection"],
            annotations={
                "smarter.sh/connection": "example_connection",
                "smarter.sh/created_by": "smarter_api_connection_broker",
            },
        )
        connection = PydanticApiConnection(
            baseUrl="http://localhost:9357/",
            apiKey="12345-top-secret-67890-fghij",
            authMethod="token",
            timeout=30,
            proxyProtocol="http",
            proxyHost="proxy.example.com",
            proxyPort=8080,
            proxyUsername="proxyuser",
            proxyPassword="proxypass",
        )

        spec = SAMApiConnectionSpec(
            connection=connection,
        )
        status = SAMConnectionCommonStatus(
            account_number="2194-1233-0815",
            username="admin_user",
            recordLocator="abc123def456",
            created=datetime.now(),
            modified=datetime.now(),
        )
        sam_api_connection = SAMApiConnection(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=metadata,
            spec=spec,
            status=status,
        )
        # validate our results by round-tripping the data through the Pydantic model
        data = json.loads(sam_api_connection.model_dump_json())
        return self.json_response_ok(command=command, data=data)

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Discard the cached copy of the ApiConnection.

        Call it after every change to the ApiConnection.
        """
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)

        # self.connection would create a deleted connection again, from the manifest.
        connection = self._connection
        if connection:
            ApiConnection.get_cached_object(invalidate=True, pk=connection.pk)
        super().cache_invalidations()

    def get(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the ApiConnections that the user may read, for the cli's ``get`` command.

        .. code-block:: python

            broker.get(request, name="weather_api")  # the ApiConnection of that name, if there is one

        :param request: The api request.
        :param args: Unused.
        :param kwargs: ``name`` returns only the ApiConnections with that name. An annotation selector filters them
            further.
        :returns: A response that contains the titles of the columns, and one item for each ApiConnection.
        :raises SAMConnectionBrokerError: If an ApiConnection can't be serialized.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.get.__name__)
        name: Optional[str] = kwargs.get(SAMMetadataKeys.NAME.value, None)
        items: list[SmarterDictType] = []

        # generate a QuerySet of ApiConnection objects that match our search criteria
        if name:
            api_connections = ApiConnection.objects.filter(name=name).with_read_permission_for(user=self.user)  # type: ignore
        else:
            api_connections = ApiConnection.objects.with_read_permission_for(user=self.user)  # type: ignore
        api_connections = self.filter_by_annotation_selector(api_connections, kwargs)

        model_titles = self.get_model_titles(serializer=self.SerializerClass())

        # iterate over the QuerySet and use the manifest controller to create a Pydantic model dump for each ApiConnection
        for api_connection in api_connections:
            try:
                self.connection_init()
                self._connection = api_connection

                model_dump = self.SerializerClass(api_connection).data
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)

            except Exception as e:
                raise SAMConnectionBrokerError(message=str(e), thing=self.kind, command=command) from e
        data: SmarterDictType = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: model_titles,
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the ApiConnection that the manifest describes, for the cli's ``apply`` command.

        Only the fields that differ are changed, and an ApiConnection that already matches the manifest isn't saved
        again. The tags are always set.

        .. code-block:: yaml

            apiVersion: smarter.sh/v1
            kind: ApiConnection
            metadata:
              name: weather_api
              description: The city's weather service
              version: 1.0.0
            spec:
              connection:
                baseUrl: https://api.example.com
                apiKey: weather_api_key # the name of a Secret
                authMethod: token
                timeout: 30

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A response that contains the result of the command.
        :raises SAMBrokerNotReadyError: If there is no manifest to create the ApiConnection from.
        :raises SAMBrokerPermissionError: If the user may not change the ApiConnection.
        :raises SAMConnectionBrokerError: If there is no user, or if saving the ApiConnection fails.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s. Manifest data: %s, Manifest: %s",
            self.kind,
            self.name,
            args,
            kwargs,
            self.manifest_metadata.get("name") if self.manifest_metadata else None,
            self.manifest.metadata.name if self.manifest and self.manifest.metadata else None,
        )
        command = SmarterJournalCliCommands(self.apply.__name__)
        readonly_fields = ["id", "created_at", "updated_at", "tags"]

        if not self.user:
            raise SAMConnectionBrokerError(
                message="User not set for broker. Cannot apply manifest.",
                thing=self.kind,
                command=command,
            )

        if self.connection is None:
            raise SAMBrokerNotReadyError(
                message="No connection found. Cannot apply manifest.",
                thing=self.kind,
                command=command,
            )
        self.verify_ownership(self.connection, command)

        # update the spec
        data = self.manifest_to_django_orm()
        tags = data.get("tags", [])
        for field in readonly_fields:
            data.pop(field, None)

        try:
            updated = self._assign_changed_connection_fields(self.connection, data)
            if isinstance(self.connection, ApiConnection):
                if updated:
                    self.connection.save()
                    logger.info("updated ApiConnection %s", self.connection.name)
                self.connection.tags.set(tags)
        except Exception as e:
            raise SAMConnectionBrokerError(message=str(e), thing=self.kind, command=command) from e
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def _assign_changed_connection_fields(self, connection: ApiConnection, data: SmarterDictType) -> bool:
        """
        Copy onto the ApiConnection each of the manifest's fields whose value differs from the row's.

        The api key and the proxy password are foreign keys to Secrets, so they are set to the
        broker's resolved Secrets rather than to the manifest's values.

        :param connection: The broker's ApiConnection. Changed in place, not saved.
        :param data: The manifest's fields, from :meth:`manifest_to_django_orm`, without the read-only ones.
        :returns: True if any field was changed.
        """
        updated = False
        api_key_name = to_snake_case(SAMApiConnectionSpecConnectionKeys.API_KEY.value)
        proxy_password_name = to_snake_case(SAMApiConnectionSpecConnectionKeys.PROXY_PASSWORD.value)
        # compare each field with the row's current value, so that re-applying an
        # unchanged manifest doesn't save the row (and fire its receivers) again.
        for key, value in data.items():
            if key == api_key_name:
                if self.api_key_secret and connection.api_key_id != self.api_key_secret.id:  # type: ignore[union-attr]
                    setattr(connection, key, self.api_key_secret)
                    logger.info("setting api_key Secret <Fk> to %s", value)
                    updated = True
            elif key == proxy_password_name:
                if (
                    self.proxy_password_secret
                    and connection.proxy_password_id != self.proxy_password_secret.id  # type: ignore[union-attr]
                ):
                    setattr(connection, key, self.proxy_password_secret)
                    logger.info(
                        "setting proxy_password Secret <Fk> to %s",
                        value,
                    )
                    updated = True
            elif getattr(connection, key, None) != value:
                setattr(connection, key, value)
                # the field's name only: its value may be a host, a user name or a url.
                logger.info("updating %s of %s %s", key, self.kind, connection.name)
                updated = True
        return updated

    def prompt(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: an ApiConnection can't be prompted.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of the ApiConnection, for the cli's ``describe`` command.

        It contains the names of the Secrets, never their values.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A response that contains the manifest.
        :raises SAMBrokerNotFoundError: If the user may read no ApiConnection of that name.
        :raises SAMConnectionBrokerError: If the manifest can't be serialized.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.describe.__name__)

        if self.manifest is None:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

        try:
            data = self.manifest.model_dump()
            return self.json_response_ok(command=command, data=data)
        except Exception as e:
            raise SAMConnectionBrokerError(message=str(e), thing=self.kind, command=command) from e

    @classmethod
    def dependents(cls, instance: ApiConnection) -> SAMDependents:
        """
        Return the ApiPlugins and Vectorstores that use an ApiConnection.

        :param instance: The ApiConnection.
        :returns: The ApiPlugins and Vectorstores whose ``spec.connection`` is the ApiConnection, by kind.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.models import PluginDataApi, PluginMeta
        from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        plugins = PluginMeta.objects.filter(
            id__in=PluginDataApi.objects.filter(connection=instance).values("plugin_id")
        )
        return [
            (SAMKinds.API_PLUGIN.value, plugins),
            (SAMKinds.VECTORSTORE.value, VectorstoreMeta.objects.filter(connection=instance)),
        ]

    @classmethod
    def references(cls, instance: ApiConnection) -> SAMDependents:
        """
        Return the resources that an ApiConnection uses: the Secrets of its api key and of its proxy's password.

        :param instance: The ApiConnection.
        :returns: The Secrets, by kind.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        secret_ids = [instance.api_key_id, instance.proxy_password_id]  # type: ignore[attr-defined]
        return [(SAMKinds.SECRET.value, Secret.objects.filter(pk__in=[pk for pk in secret_ids if pk]))]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for each ApiPlugin and Vectorstore that uses this ApiConnection, which prevents its deletion.

        :returns: The brokers.
        """
        return self.dependency_brokers_for(self.connection)

    def delete(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the ApiConnection, for the cli's ``delete`` command, unless another resource uses it.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty response.
        :raises SAMBrokerNotFoundError: If the user may read no ApiConnection of that name.
        :raises SAMBrokerPermissionError: If the user may not delete the ApiConnection.
        :raises SAMBrokerDependenciesError: If an ApiPlugin or a Vectorstore uses the ApiConnection.
        :raises SAMConnectionBrokerError: If there is no user, or if deleting the ApiConnection fails.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.delete.__name__)

        if not self.user:
            raise SAMConnectionBrokerError(
                message="User not set for broker. Cannot delete manifest.",
                thing=self.kind,
                command=command,
            )

        self.verify_ownership(self.connection, command)
        self.verify_no_dependencies(command)
        if self.connection:
            try:
                self.connection.delete()
                self._connection = None
                self.cache_invalidations()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                raise SAMConnectionBrokerError(message=str(e), thing=self.kind, command=command) from e
        raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

    def deploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: an ApiConnection can't be deployed.

        It can be used as soon as it has been applied.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(message="Deploy not implemented", thing=self.kind, command=command)

    def undeploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: an ApiConnection can't be undeployed.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(message="Undeploy not implemented", thing=self.kind, command=command)

    def logs(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: an ApiConnection has no log of its own.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError(message="Logs not implemented", thing=self.kind, command=command)
