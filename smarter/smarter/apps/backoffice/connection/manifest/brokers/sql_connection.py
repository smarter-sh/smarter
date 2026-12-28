# pylint: disable=W0718,C0302
"""
The broker of the kind SqlConnection, which executes the cli's commands for the addresses and credentials of databases.

:class:`SAMSqlConnectionBroker` is registered for the kind by
:class:`~smarter.apps.backoffice.connection.apps.ConnectionConfig`. The cli api creates it for each command, and other
brokers create it to inspect the SqlConnections that their resources use.

It converts between the manifest,
:class:`~smarter.apps.backoffice.connection.manifest.models.sql_connection.model.SAMSqlConnection`, and the Django
model, :class:`~smarter.apps.backoffice.connection.models.SqlConnection`. The two differ in the spelling of the fields,
and in that a manifest refers to a Secret by name where the model has a foreign key.
"""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional, Type

from django.db import transaction

from smarter.apps.backoffice.connection.manifest.models.common.connection.metadata import (
    SAMConnectionCommonMetadata,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.status import (
    SAMConnectionCommonStatus,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.enum import (
    DbEngines,
    DBMSAuthenticationMethods,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.model import (
    SAMSqlConnection,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.spec import (
    Connection as PydanticSqlConnection,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.spec import (
    SAMSqlConnectionSpec,
)
from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.backoffice.connection.serializers import SqlConnectionSerializer
from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMSqlConnectionSpecConnectionKeys,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import (
    SAMDependency,
    SAMDependents,
    memoized_dependencies,
)
from smarter.apps.core.secret.models import Secret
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


class SAMSqlConnectionBroker(SAMConnectionBaseBroker[SqlConnection]):
    """
    Execute the cli's commands for a SqlConnection, and convert between its manifest and its Django model.

    The commands ``apply``, ``get``, ``describe``, ``delete`` and ``manifest`` are supported. A SqlConnection can't be
    deployed or prompted, and has no log of its own.

    The manifest comes from the request if it contains one, as for ``apply``, and is otherwise built from the
    SqlConnection in the database, as for ``describe``. In both, ``password`` and ``proxyPassword`` are the names of
    Secrets. The broker resolves the names to Secrets, and never returns their values.

    .. code-block:: python

        broker = SAMSqlConnectionBroker(request, name="stackademy_sql", kind="SqlConnection")
        broker.connection.hostname  # "mysql.example.com"

    ``apply`` runs in one database transaction. If it fails, e.g. because the manifest names a Secret that doesn't
    exist, no SqlConnection is created or changed.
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

    # override the base abstract manifest model with the SqlConnection model
    _manifest: Optional[SAMSqlConnection] = None
    """The manifest that the broker has read or built, or None.

    Read :attr:`manifest` instead.
    """

    _pydantic_model: Type[SAMSqlConnection] = SAMSqlConnection
    """The Pydantic model of the manifest."""

    _connection: Optional[SqlConnection] = None
    """The SqlConnection that the broker has found or created, or None.

    Read :attr:`connection` instead.
    """

    _password_secret: Optional[Secret] = None
    """The Secret that :attr:`password_secret` has found, or None."""

    _proxy_password_secret: Optional[Secret] = None
    """The Secret that :attr:`proxy_password_secret` has found, or None."""

    def connection_init(self) -> None:
        """
        Forget the manifest, the SqlConnection and its Secrets, so that the broker can be used for another one.

        :meth:`get` calls it for each SqlConnection that it returns.
        """
        super().connection_init()
        self._manifest = None
        self._connection = None
        self._password_secret = None
        self._proxy_password_secret = None

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def SerializerClass(self) -> Type[SqlConnectionSerializer]:
        """
        Return the serializer with which :meth:`get` serializes each SqlConnection.

        :returns: :class:`~smarter.apps.backoffice.connection.serializers.SqlConnectionSerializer`.
        """
        return SqlConnectionSerializer

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name and the instance's id, formatted for the log.

        .. code-block:: python

            broker.formatted_class_name  # "SAMSqlConnectionBroker[139994400629440]"

        :returns: The formatted class name.
        """
        return self.formatted_text(f"{SAMSqlConnectionBroker.__name__}[{id(self)}]")

    ORMMetaModelClass = SqlConnection
    """The Django model that holds the resource's name and owner, which is :class:`SqlConnection` itself."""

    @property
    def ORMModelClass(self) -> Type[SqlConnection]:
        """
        Return the Django model that stores the resource.

        :returns: :class:`~smarter.apps.backoffice.connection.models.SqlConnection`.
        """
        return SqlConnection

    @property
    def SAMModelClass(self) -> Type[SAMSqlConnection]:
        """
        Return the Pydantic model of the manifest.

        :returns: :class:`~smarter.apps.backoffice.connection.manifest.models.sql_connection.model.SAMSqlConnection`.
        """
        return SAMSqlConnection

    @property
    def kind(self) -> str:
        """
        Return the SAM kind that the broker manages.

        :returns: ``SqlConnection``.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMSqlConnection]:
        """
        Return the manifest, from the request or, if the request has none, built from the SqlConnection in the database.

        A manifest that is built from the database contains the names of the Secrets, never their values, so that it can
        be applied again.

        :returns: The manifest, or None if there is neither a manifest in the request nor a SqlConnection.
        :raises SAMBrokerNotReadyError: If the SqlConnection lacks data that a manifest needs, e.g. a database engine.
        :raises SAMConnectionBrokerError: If the broker holds a manifest of another kind.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMSqlConnection):
                raise SAMConnectionBrokerError(
                    f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                )
            return self._manifest
        logger.debug(
            "property called for %s %s %s",
            self.kind,
            self._name,
            self.user_profile,
        )

        # 1.) prioritize the client's manifest data if available. if it was provided
        #     in the request body then this is the authoritative source.
        if self.manifest_data is not None:
            self._manifest = SAMSqlConnection.model_validate(self.manifest_sections)
        # 2.) next, (and only if there is no manifest data) try to initialize
        #     from existing SqlConnection model if available
        elif self.connection:
            metadata = self.sam_connection_metadata()
            if not metadata:
                raise SAMBrokerNotImplementedError(
                    f"{self.formatted_class_name} manifest cannot be constructed without connection metadata.",
                    thing=self.kind,
                    command=SmarterJournalCliCommands.APPLY,
                )
            status = self.sam_connection_status()
            if not status:
                raise SAMBrokerNotImplementedError(
                    f"{self.formatted_class_name} manifest cannot be constructed without connection status.",
                    thing=self.kind,
                    command=SmarterJournalCliCommands.APPLY,
                )
            if self.connection is None:
                raise SAMBrokerNotReadyError(
                    f"{self.formatted_class_name} manifest cannot be constructed without connection.",
                    thing=self.kind,
                    command=SmarterJournalCliCommands.APPLY,
                )
            if (
                self.connection.db_engine is None
                or self.connection.use_ssl is None
                or self.connection.pool_size is None
                or self.connection.max_overflow is None
            ):
                raise SAMBrokerNotReadyError(
                    f"{self.kind} {self.connection.name} has no db engine, use ssl, pool size or max overflow. Cannot build manifest.",
                    thing=self.kind,
                    command=SmarterJournalCliCommands.APPLY,
                )
            spec = SAMSqlConnectionSpec(
                sharing=self.connection.sharing,  # type: ignore[arg-type]
                connection=PydanticSqlConnection(
                    dbEngine=self.connection.db_engine,
                    hostname=self.connection.hostname,
                    port=self.connection.port,
                    database=self.connection.database,
                    username=self.connection.username,
                    # the Secrets' names, as a manifest gives them, never their values: this manifest is
                    # what describe returns, and what apply reads back.
                    password=self.connection.password.name if self.connection.password else None,
                    timeout=self.connection.timeout,
                    useSsl=self.connection.use_ssl,
                    sslCert=self.connection.ssl_cert,
                    sslKey=self.connection.ssl_key,
                    sslCa=self.connection.ssl_ca,
                    proxyHost=self.connection.proxy_host,
                    proxyPort=self.connection.proxy_port,
                    proxyUsername=self.connection.proxy_username,
                    proxyPassword=self.connection.proxy_password.name if self.connection.proxy_password else None,
                    sshKnownHosts=self.connection.ssh_known_hosts,
                    poolSize=self.connection.pool_size,
                    maxOverflow=self.connection.max_overflow,
                    authenticationMethod=self.connection.authentication_method,
                ),
            )

            self._manifest = SAMSqlConnection(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=metadata,
                spec=spec,
                status=status,
            )
            return self._manifest
        else:
            logger.debug("could not be initialized")
        return self._manifest

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest to the field values of a SqlConnection.

        The keys are in snake_case. ``password`` and ``proxy_password`` are Secrets, which this method looks up by the
        names in the manifest.

        :returns: The field values, by field name.
        :raises SAMBrokerNotReadyError: If there is no manifest.
        :raises SAMBrokerNotFoundError: If the manifest names a Secret that isn't found. The message names the field.
        """
        logger.debug(
            "called for %s %s %s",
            self.kind,
            self.name,
            self.user_profile,
        )
        metadata = super().manifest_to_django_orm()
        if self.manifest is None or self.manifest.spec.connection is None:
            raise SAMBrokerNotReadyError(
                message="Manifest or connection spec is not set",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        connection = self.manifest.spec.connection.model_dump()  # type: ignore
        connection = self.to_snake_case(connection)
        if not isinstance(connection, dict):
            logger.debug(
                "recasting connection: %s (%s)",
                connection,
                type(connection),
            )
            connection = json.loads(json.dumps(connection))
        connection[SAMMetadataKeys.NAME.value] = self.manifest.metadata.name
        connection[SAMMetadataKeys.DESCRIPTION.value] = self.manifest.metadata.description
        connection[SAMMetadataKeys.VERSION.value] = self.manifest.metadata.version
        connection[SAMKeys.KIND.value] = self.kind

        # spec.connection's password and proxyPassword are the names of Secrets. Each is resolved
        # with the same lookup that the connection itself uses, so that a Secret that is named but
        # can't be found is the client's error, a 404, and not a connection without a password.
        password_key = str(self.to_snake_case(SAMSqlConnectionSpecConnectionKeys.PASSWORD.value))
        password_name = connection.get(password_key)
        password_secret = None
        if password_name:
            password_secret = self.password_secret
            self.raise_if_secret_not_found(password_secret, "password", password_name)
        connection[password_key] = password_secret

        proxy_password_key = str(self.to_snake_case(SAMSqlConnectionSpecConnectionKeys.PROXY_PASSWORD.value))
        proxy_password_name = connection.get(proxy_password_key)
        proxy_password_secret = None
        if proxy_password_name:
            proxy_password_secret = self.proxy_password_secret
            self.raise_if_secret_not_found(proxy_password_secret, "proxyPassword", proxy_password_name)
        connection[proxy_password_key] = proxy_password_secret

        orm_dict = {**metadata, **connection}
        return orm_dict

    def raise_if_secret_not_found(self, secret: Optional[Secret], field: str, name: str) -> None:
        """
        Raise an error if a Secret that the manifest names wasn't found.

        The api answers it with status 404.

        :param secret: The Secret that was looked up, or None if there is none.
        :param field: The field of ``spec.connection`` that names the Secret, e.g. ``password``.
        :param name: The name of the Secret.
        :raises SAMBrokerNotFoundError: If ``secret`` is None.
        """
        if secret is not None:
            return
        raise SAMBrokerNotFoundError(
            message=f"spec.connection.{field}: {Secret.__name__} {name} not found",
            thing=self.kind,
            command=SmarterJournalCliCommands.APPLY,
        )

    @property
    def password_secret(self) -> Optional[Secret]:
        """
        Return the Secret that ``spec.connection.password`` names, if the user may read it.

        If no Secret is named or found, a warning is logged.

        :returns: The Secret, or None if none is named or found.
        """
        if self._password_secret:
            return self._password_secret
        name = None
        try:
            if self.manifest:
                name = self.manifest.spec.connection.password
            elif self.connection and self.connection.password:
                name = self.connection.password.name
            self._password_secret = Secret.objects.filter(name=name).with_read_permission_for(self.user).first()  # type: ignore
            if not self._password_secret:
                raise Secret.DoesNotExist()
            return self._password_secret
        except Secret.DoesNotExist:
            logger.warning(
                "password Secret %s not found for %s",
                name or "(name is missing)",
                self.user_profile,
            )
        return None

    @property
    def proxy_password_secret(self) -> Optional[Secret]:
        """
        Return the Secret that ``spec.connection.proxyPassword`` names, if it belongs to the user.

        Unlike :attr:`password_secret`, it doesn't find a Secret that someone else shares with the user. If a Secret is
        named but not found, a warning is logged.

        :returns: The Secret, or None if none is named or found.
        """
        if self._proxy_password_secret:
            return self._proxy_password_secret
        name = None
        try:
            if self.manifest:
                name = self.manifest.spec.connection.proxyPassword
            elif self.connection and self.connection.proxy_password:
                name = self.connection.proxy_password.name
            if not name:
                # a connection need not use a proxy.
                return None
            self._proxy_password_secret = Secret.objects.get(
                user_profile=self.user_profile,
                name=name,
            )
            return self._proxy_password_secret
        except Secret.DoesNotExist:
            logger.warning(
                "proxy password Secret %s not found for %s",
                name or "(name is missing)",
                self.user_profile,
            )
        return None

    @property
    def connection(self) -> Optional[SqlConnection]:
        """
        Return the SqlConnection with the broker's name that the user may read.

        This property only reads. :meth:`apply` creates a new SqlConnection, inside its transaction, so that an apply
        that fails leaves nothing behind.

        :returns: The SqlConnection, or None if the user may read none of that name.
        """
        if self._connection:
            return self._connection

        name = self.to_snake_case(self.name)  # type: ignore
        if not name:
            logger.warning(
                "name is missing. Cannot retrieve connection.",
            )
            return None

        self._connection = SqlConnection.objects.filter(name=name).with_read_permission_for(self.user).first()  # type: ignore
        if self._connection is None:
            logger.debug("%s %s not found for %s", self.kind, name, self.user_profile)
            return None

        logger.debug(
            "%s found for %s",
            self._connection.name,
            self._connection.user_profile,
        )
        return self._connection

    def new_connection(self) -> SqlConnection:
        """
        Create a SqlConnection for the manifest, without saving it.

        :meth:`apply` sets its fields and saves it inside its transaction, so that a failed apply rolls it back.

        :returns: The new SqlConnection, which belongs to the broker's user profile.
        :raises SAMConnectionBrokerError: If the broker has no user profile.
        """
        user_profile = self.user_profile
        if user_profile is None:
            raise SAMConnectionBrokerError(
                message=f"{self.kind} {self.name} has no user profile to own it",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        logger.debug("building a new %s %s for %s", self.kind, self.name, user_profile)
        connection = SqlConnection(user_profile=user_profile)
        return connection

    @contextmanager
    def forget_connection_on_failure(self) -> Generator[None]:
        """
        Forget the broker's SqlConnection if the ``with`` block raises an exception.

        :meth:`apply` uses it inside its transaction. The rollback restores the database, but not the instance that the
        broker holds, which would still have the values that weren't saved. Once it is forgotten, the next read of
        :attr:`connection` queries the database again.

        :returns: A context manager, which yields nothing.
        :raises Exception: The exception that the block raised, unchanged.
        """
        try:
            yield
        except Exception:
            self._connection = None
            raise

    @property
    def is_valid(self) -> bool:
        """
        Return whether the SqlConnection exists and its database can be reached.

        .. warning::

            Reading this property queries the database. See
            :meth:`SqlConnection.validate() <smarter.apps.backoffice.connection.models.SqlConnection.validate>`.

        :returns: True if the database can be reached and accepts the credentials. False otherwise, and the reason is
            logged.
        """
        if self.connection is None:
            logger.warning(
                "failed: connection is None for %s %s",
                self.kind,
                self.name or "(name is missing)",
            )
            return False
        try:
            if self.connection.validate():
                logger.info(
                    "succeeded for %s %s",
                    self.kind,
                    self.name or "(name is missing)",
                )
                if self.manifest is not None:
                    return True
                logger.warning(
                    "failed for %s %s: manifest is missing",
                    self.kind,
                    self.name or "(name is missing)",
                )

        except Exception as e:
            logger.warning("failed for %s %s", self.kind, str(e))
        return False

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Discard the cached copy of the SqlConnection.

        Call it after every change to the SqlConnection.
        """
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        # self.connection would create a deleted connection again, from the manifest.
        connection = self._connection
        if connection:
            SqlConnection.get_cached_object(invalidate=True, pk=connection.pk)
        super().cache_invalidations()

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest, for the cli's ``manifest`` command.

        The example describes a local MySQL database. It is built with the Pydantic models, so it is always valid.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A response that contains the manifest.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.get.__name__)

        metadata = SAMConnectionCommonMetadata(
            name="example_connection",
            description="Example database connection",
            version="0.1.0",
            tags=["example", "sql", "connection"],
            annotations={
                "smarter.sh/connection": "example_connection",
                "smarter.sh/created_by": "smarter_sql_connection_broker",
            },
        )
        connection = PydanticSqlConnection(
            dbEngine=DbEngines.MYSQL.value,
            hostname="localhost",
            port=3306,
            database="example_db",
            username="example_user",
            password="example_password",
            timeout=30,
            useSsl=False,
            sslCert="",
            sslKey=None,
            sslCa=None,
            proxyHost=None,
            proxyPort=None,
            proxyUsername=None,
            proxyPassword=None,
            sshKnownHosts=None,
            poolSize=5,
            maxOverflow=10,
            authenticationMethod=DBMSAuthenticationMethods.TCPIP.value,
        )
        spec = SAMSqlConnectionSpec(connection=connection)
        status = SAMConnectionCommonStatus(
            account_number="123456789012",
            username="example_user",
            recordLocator="example_record_locator",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )
        sam_sql_connection = SAMSqlConnection(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=metadata,
            spec=spec,
            status=status,
        )

        data = json.loads(sam_sql_connection.model_dump_json())
        return self.json_response_ok(command=command, data=data)

    def get(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the SqlConnections that the user may read, for the cli's ``get`` command.

        .. code-block:: python

            broker.get(request, name="stackademy_sql")  # the SqlConnection of that name, if there is one

        :param request: The api request.
        :param args: Unused.
        :param kwargs: ``name`` returns only the SqlConnections with that name. An annotation selector filters them
            further.
        :returns: A response that contains the titles of the columns, and one item for each SqlConnection.
        :raises SAMConnectionBrokerError: If a SqlConnection can't be serialized.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.get.__name__)
        name: Optional[str] = kwargs.get(SAMMetadataKeys.NAME.value)
        items: list[SmarterDictType] = []

        # generate a QuerySet of SqlConnection objects that match our search criteria
        if name:
            sql_connections = SqlConnection.objects.filter(name=name).with_read_permission_for(self.user)  # type: ignore
        else:
            sql_connections = SqlConnection.objects.with_read_permission_for(self.user)  # type: ignore
        sql_connections = self.filter_by_annotation_selector(sql_connections, kwargs)

        model_titles = self.get_model_titles(serializer=self.SerializerClass())

        # iterate over the QuerySet and use the manifest controller to create a Pydantic model dump for each SqlConnection
        for sql_connection in sql_connections:
            try:
                self.connection_init()
                self._connection = sql_connection

                model_dump = self.SerializerClass(sql_connection).data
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
        Create or update the SqlConnection that the manifest describes, for the cli's ``apply`` command.

        Everything is written in one transaction. If anything fails, e.g. because the manifest names a password Secret
        that doesn't exist, a new SqlConnection isn't created, and an existing one keeps its values.

        Saving the SqlConnection also tests it: see
        :meth:`SqlConnection.validate() <smarter.apps.backoffice.connection.models.SqlConnection.validate>`. A database
        that can't be reached doesn't cause the command to fail.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A response that contains the result of the command.
        :raises SAMBrokerNotReadyError: If there is no manifest.
        :raises SAMBrokerNotFoundError: If the manifest names a Secret that isn't found.
        :raises SAMBrokerPermissionError: If the user may not change the existing SqlConnection of that name.
        :raises SAMConnectionBrokerError: If there is no user profile, or if saving the SqlConnection fails.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s. Manifest data: %s, Manifest: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
            self.manifest_metadata.get("name") if self.manifest_metadata else None,
            self.manifest.metadata.name if self.manifest else None,
        )
        command = SmarterJournalCliCommands(self.apply.__name__)
        readonly_fields = ["id", "created_at", "updated_at", "tags"]

        existing_connection = self.connection
        if existing_connection is not None:
            self.verify_ownership(existing_connection, command)

        # a new connection is created inside the transaction, after the manifest's Secrets are
        # resolved, so that an apply that fails, e.g. on a password Secret that doesn't exist,
        # rolls it back rather than leaving a connection without a password behind.
        with transaction.atomic(), self.forget_connection_on_failure():
            data = self.manifest_to_django_orm()
            tags = data.get("tags", [])
            for field in readonly_fields:
                data.pop(field, None)

            connection = existing_connection
            if connection is None:
                connection = self.new_connection()
                self._connection = connection
                self._created = True
            for key, value in data.items():
                setattr(connection, key, value)
            try:
                connection.save()
                connection.tags.set(tags)
            except Exception as e:
                raise SAMConnectionBrokerError(message=str(e), thing=self.kind, command=command) from e
        if self._created:
            logger.info("created %s %s for %s", self.kind, connection.name, self.user_profile)
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: a SqlConnection can't be prompted.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of the SqlConnection, for the cli's ``describe`` command.

        It contains the names of the Secrets, never their values.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: ``name`` is the name of the SqlConnection, if the broker doesn't have one yet.
        :returns: A response that contains the manifest.
        :raises SAMBrokerNotReadyError: If the user isn't signed in.
        :raises SAMBrokerNotFoundError: If the user may read no SqlConnection of that name.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.describe.__name__)
        self.set_and_verify_name_param(command, *args, **kwargs)
        if self.user is None or not self.user.is_authenticated:
            raise SAMBrokerNotReadyError(
                message="User is not authenticated or is not set. Cannot describe.",
                thing=self.kind,
                command=command,
            )

        if self.manifest is None:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

        model = self.manifest.model_dump()
        return self.json_response_ok(command=command, data=model)

    @classmethod
    def dependents(cls, instance: SqlConnection) -> SAMDependents:
        """
        Return the SqlPlugins that use a SqlConnection, and the Database that it was made for.

        :param instance: The SqlConnection.
        :returns: The SqlPlugins whose ``spec.connection`` is the SqlConnection, and the Database, by kind.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.models import PluginDataSql, PluginMeta
        from smarter.apps.backoffice.storage.models import Database
        from smarter.apps.core.platform.sam.kinds import SAMKinds

        plugins = PluginMeta.objects.filter(
            id__in=PluginDataSql.objects.filter(connection=instance).values("plugin_id")
        )
        return [
            (SAMKinds.SQL_PLUGIN.value, plugins),
            (SAMKinds.DATABASE.value, Database.objects.filter(connection=instance)),
        ]

    @classmethod
    def references(cls, instance: SqlConnection) -> SAMDependents:
        """
        Return the resources that a SqlConnection uses: the Secrets of its password and of its SSH server's password.

        :param instance: The SqlConnection.
        :returns: The Secrets, by kind.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        secret_ids = [instance.password_id, instance.proxy_password_id]  # type: ignore[attr-defined]
        return [(SAMKinds.SECRET.value, Secret.objects.filter(pk__in=[pk for pk in secret_ids if pk]))]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """
        Return a broker for each SqlPlugin and Database that uses this SqlConnection, which prevents its deletion.

        :returns: The brokers.
        """
        return self.dependency_brokers_for(self.connection)

    def delete(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the SqlConnection, for the cli's ``delete`` command, unless another resource uses it.

        The database to which it refers isn't affected.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty response.
        :raises SAMBrokerNotFoundError: If the user may read no SqlConnection of that name.
        :raises SAMBrokerPermissionError: If the user may not delete the SqlConnection.
        :raises SAMBrokerDependenciesError: If a SqlPlugin or a Database uses the SqlConnection.
        :raises SAMConnectionBrokerError: If deleting the SqlConnection fails.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.delete.__name__)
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
        Refuse the command: a SqlConnection can't be deployed.

        It can be used as soon as it has been applied.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(message="Deploy not implemented", thing=self.kind, command=command)

    def undeploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: a SqlConnection can't be undeployed.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(message="Undeploy not implemented", thing=self.kind, command=command)

    def logs(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the command: a SqlConnection has no log of its own.

        :param request: The api request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Nothing, since it always raises an exception.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            self.user_profile,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError(message="Logs not implemented", thing=self.kind, command=command)
