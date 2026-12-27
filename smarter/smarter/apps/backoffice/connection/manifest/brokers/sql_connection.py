# pylint: disable=W0718,C0302
"""Smarter Api SqlConnection Manifest handler."""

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
    Broker for Smarter API SQL Connection manifests.

    This class is responsible for loading, validating, and parsing Smarter API YAML SqlConnection manifests,
    and initializing the corresponding Pydantic model. It provides generic services for SQL connections,
    such as instantiation, creation, update, and deletion.

    **Example Usage:**

        .. code-block:: python

            broker = SAMSqlConnectionBroker()
            manifest = broker.manifest  # Returns the loaded manifest as a Pydantic model
            orm_dict = broker.manifest_to_django_orm()  # Converts manifest to Django ORM dict

    .. seealso::

        - :class:`SAMConnectionBaseBroker`
        - :class:`SAMSqlConnection`
        - :class:`SqlConnection`

    **Raises:**

        - SAMBrokerNotReadyError: If required parameters (e.g., user profile, manifest) are missing.
        - SAMConnectionBrokerError: For invalid connection data or failed operations.

    .. important::

        This broker caches loaded manifests and connections for efficiency. Always check for existence before accessing properties.
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    # override the base abstract manifest model with the SqlConnection model
    _manifest: Optional[SAMSqlConnection] = None
    _pydantic_model: Type[SAMSqlConnection] = SAMSqlConnection
    _connection: Optional[SqlConnection] = None
    _password_secret: Optional[Secret] = None
    _proxy_password_secret: Optional[Secret] = None

    def connection_init(self) -> None:
        """
        Initialize or reset the connection and related cached properties.

        This method clears the cached `SqlConnection` instance and associated secrets,
        allowing for re-initialization or reloading of the connection data.

        **Example Usage:**

            .. code-block:: python

                broker.connection_init()
                connection = broker.connection  # Re-initialized connection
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
        Returns the SerializerClass class used by the broker for SQL connection objects.

        This property provides the appropriate SerializerClass for converting `SqlConnection` ORM instances
        to and from Python data structures, typically for API responses or internal processing.

        :returns: The SerializerClass class (`SqlConnectionSerializer`) for SQL connection objects.

        .. seealso::

            - :class:`SqlConnectionSerializer`
            - :class:`SqlConnection`

        **Example Usage:**

            .. code-block:: python

                serializer_cls = broker.SerializerClass
                SerializerClass = serializer_cls(sql_connection_instance)
                data = SerializerClass.data
        """
        return SqlConnectionSerializer

    @property
    def formatted_class_name(self) -> str:
        """
        Returns a formatted class name string for logging.

        The class name and the instance's id, as the other brokers log it, e.g.
        ``SAMSqlConnectionBroker[139994400629440]``.

        :returns: The formatted class name.

        .. seealso::

            - :meth:`SAMConnectionBaseBroker.formatted_class_name`
        """
        return self.formatted_text(f"{SAMSqlConnectionBroker.__name__}[{id(self)}]")

    ORMMetaModelClass = SqlConnection
    """The Django ORM model that holds the resource's name and owner: :class:`SqlConnection`."""

    @property
    def ORMModelClass(self) -> Type[SqlConnection]:
        """
        Returns the Django ORM model class associated with this broker.

        This property provides the concrete model used for SQL connection objects in the database.
        It is essential for operations that require direct interaction with the ORM, such as queries,
        creation, updates, and deletions.

        :returns: The Django model class (`SqlConnection`) for SQL connection records.

        .. seealso::

            - :class:`SqlConnection`
            - :meth:`SerializerClass`

        **Example Usage:**

            .. code-block:: python

                model_cls = broker.ORMModelClass
                queryset = model_cls.objects.filter(account=account)
        """
        return SqlConnection

    @property
    def SAMModelClass(self) -> Type[SAMSqlConnection]:
        """
        Return the Pydantic model class for the broker.

        :return: The Pydantic model class definition for the broker.
        :rtype: Type[SAMSqlConnection]
        """
        return SAMSqlConnection

    @property
    def kind(self) -> str:
        """
        Returns the manifest kind string for this broker.

        This property identifies the type of manifest handled by the broker, which is used for validation,
        routing, and manifest processing logic. The value is typically a constant defined for the SQL connection manifest.

        :returns: The manifest kind string (e.g., ``"SqlConnection"``).

        .. seealso::

            - :data:`MANIFEST_KIND`
            - :meth:`manifest`

        **Example Usage:**

            .. code-block:: python

                if broker.kind == "SqlConnection":
                    # Proceed with SQL connection-specific logic
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMSqlConnection]:
        """
        Returns the manifest for the SQL connection as a `SAMSqlConnection` Pydantic model.

        This property loads and initializes the top-level manifest model for a SQL connection.
        If the manifest has already been loaded, it is returned from cache. Otherwise, if there is manifest data,
        a new `SAMSqlConnection` model is constructed from it.

        Child models within the manifest are automatically initialized by Pydantic when the top-level model is constructed.

        :returns: The manifest as a `SAMSqlConnection` instance, or `None` if not available.

        .. important::

            The manifest is cached after initial load for performance. If you need to reload the manifest,
            you must clear the cache manually.

        .. seealso::

            - :class:`SAMSqlConnection`
            - :meth:`manifest_to_django_orm`
            - :data:`MANIFEST_KIND`
            - :class:`SAMConnectionCommonMetadata`
            - :class:`SAMSqlConnectionSpec`

        **Example Usage:**

            .. code-block:: python

                manifest = broker.manifest
                if manifest:
                    print(manifest.metadata.name)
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
        Transform the Smarter API user manifest into a Django ORM model dictionary.

        This method converts the loaded and validated manifest (Pydantic model) into a dictionary
        suitable for creating or updating a `SqlConnection` Django ORM instance. It handles field
        name conversions, secret resolution, and metadata population.

        :returns: A dictionary representing the ORM model fields and values.

        :raises SAMBrokerNotReadyError:
            If the user profile or manifest/connection spec is not set.
        :raises SAMBrokerNotFoundError:
            If ``spec.connection.password`` or ``spec.connection.proxyPassword`` names a Secret that
            the user can't read.
        :raises SAMConnectionBrokerError:
            If the manifest data is invalid or cannot be converted.

        .. important::

            This method will resolve and attach password and proxy password secrets as model fields,
            with :meth:`password_secret` and :meth:`proxy_password_secret`.
            Read-only fields (such as ``id``, ``created_at``, ``updated_at``) are not included in the result.

        .. seealso::

            - :meth:`manifest`
            - :class:`SqlConnection`
            - :class:`Secret`

        **Example Usage:**

            .. code-block:: python

                orm_dict = broker.manifest_to_django_orm()
                connection = SqlConnection(**orm_dict)
                connection.save()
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
        Raise a 404 when a Secret that the manifest names wasn't found.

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
        Return the password secret for the SQL connection.

        This property retrieves the `Secret` object associated with the password for the current SQL connection,
        either from the manifest or the ORM model. If the secret does not exist, a warning is logged and `None` is returned.

        :returns: The password `Secret` instance, or `None` if not found.

        :raises Secret.DoesNotExist:
            If the password secret cannot be found in the database.

        .. important::

            The password secret is cached after the first lookup for efficiency. If the underlying secret changes,
            you must clear the cache to force a reload.

        .. seealso::

            - :class:`Secret`
            - :meth:`proxy_password_secret`
            - :meth:`manifest`
            - :meth:`connection`

        **Example Usage:**

            .. code-block:: python

                secret = broker.password_secret
                if secret:
                    print(secret.value)
                else:
                    print("Password secret not found.")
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
        Return the proxy password secret for the SQL connection.

        This property retrieves the `Secret` object associated with the proxy password for the current SQL connection,
        either from the manifest or the ORM model. If the secret does not exist, a warning is logged and `None` is returned.

        :returns: The proxy password `Secret` instance, or `None` if not found.

        :raises Secret.DoesNotExist:
            If the proxy password secret cannot be found in the database.

        .. important::

            - The proxy password secret is cached after the first lookup for efficiency. If the underlying secret changes, you must clear the cache to force a reload.

            - If the proxy password secret is missing, proxy authentication may fail. Always check for `None` before use.

        .. seealso::

            - :class:`Secret`
            - :meth:`password_secret`
            - :meth:`manifest`
            - :meth:`connection`

        **Example Usage:**

            .. code-block:: python

                proxy_secret = broker.proxy_password_secret
                if proxy_secret:
                    print(proxy_secret.value)
                else:
                    print("Proxy password secret not found.")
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
        Return the `SqlConnection` ORM instance for the current manifest's name, if the user can read one.

        This property only reads. It never creates a `SqlConnection`: a new one is created by
        :meth:`apply`, inside its transaction, so that an apply that fails leaves nothing behind.

        :returns: The `SqlConnection` instance, or `None` if the user can't read one of that name.

        .. important::

            - The connection is cached after the first lookup. If the underlying data changes, clear the cache to force a reload.

        .. seealso::

            - :class:`SqlConnection`
            - :meth:`apply`
            - :meth:`new_connection`

        **Example Usage:**

            .. code-block:: python

                conn = broker.connection
                if conn:
                    print(conn.connection_string)
                else:
                    print("No connection found.")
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
        Build, but don't save, the `SqlConnection` that applying the manifest creates.

        :meth:`apply` sets its fields and saves it inside its transaction, so that a failed apply
        rolls the new `SqlConnection` back with everything else it wrote.

        :returns: The new, unsaved `SqlConnection`, owned by the broker's user profile.
        :raises SAMConnectionBrokerError: If the broker has no user profile to own it.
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
        Drop the broker's cached `SqlConnection` when the block it wraps raises.

        Used inside :meth:`apply`'s transaction. The rollback undoes a new connection's row, or an
        existing connection's changed fields, in the database, but not the instance that the broker
        cached, which would then describe a connection that doesn't exist, or values that weren't
        saved. Without it, the next read of :attr:`connection` reads the database again.

        :raises Exception: Whatever the block raised, unchanged.
        """
        try:
            yield
        except Exception:
            self._connection = None
            raise

    @property
    def is_valid(self) -> bool:
        """
        Return True if the `SqlConnection` instance exists and is valid.

        This property checks whether the current SQL connection object is present and passes its internal validation logic.
        If the connection does not exist or validation fails, returns False and logs a warning.

        :returns: `True` if the connection exists and is valid, `False` otherwise.

        .. note::

            - returns `False` if no connection is found.
            - If validation fails, a warning is logged with the reason. Check logs for trouble shooting.

        .. seealso::

            - :meth:`connection`
            - :class:`SqlConnection`

        **Example Usage:**

            .. code-block:: python

                if broker.is_valid:
                    print("Connection is valid and ready.")
                else:
                    print("Connection is missing or invalid.")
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
        """Invalidate any relevant caches when the manifest or connection data changes."""
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        # self.connection would create a deleted connection again, from the manifest.
        connection = self._connection
        if connection:
            SqlConnection.get_cached_object(invalidate=True, pk=connection.pk)
        super().cache_invalidations()

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest for the `SqlConnection` model.

        This method generates and returns a sample manifest for a SQL connection, including all required fields
        and example values for supported database engines and authentication methods. The response is formatted
        as a JSON object suitable for use in API documentation, testing, or as a template for user submissions.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments (unused).
        :returns: A `SmarterJournaledJsonResponse` containing the example manifest.

        .. seealso::

            - :class:`SAMSqlConnection`
            - :class:`SAMSqlConnectionSpec`
            - :class:`SmarterJournaledJsonResponse`
            - :data:`DbEngines`
            - :data:`DBMSAuthenticationMethods`
            - :class:`SmarterJournalCliCommands`

        **Example Usage:**

            .. code-block:: python

                response = broker.example_manifest(request)
                print(response.data)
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
        Retrieve SqlConnection manifests based on search criteria.

        This method fetches SqlConnection objects from the database that match the provided
        search parameters (e.g., name) and returns their serialized representations in a JSON response.

        :raises SAMBrokerNotReadyError:
            If the required parameters (e.g., name) are not provided.
        :raises SAMConnectionBrokerError:
            If there is an error during data retrieval or serialization.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments for search criteria (e.g., name).
        :returns: A `SmarterJournaledJsonResponse` containing the serialized SqlConnection data

        .. seealso::

            - :class:`SqlConnection`
            - :class:`SqlConnectionSerializer`
            - :class:`SmarterJournaledJsonResponse`
            - :class:`SmarterJournalCliCommands`
            - :class:`SAMKeys`
            - :class:`SAMMetadataKeys`
            - :class:`SCLIResponseGet`
            - :class:`SCLIResponseGetData`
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
        Apply the manifest: copy manifest data to the Django ORM model and save to the database.

        This method loads and validates the manifest, transforms it into a Django ORM model dictionary,
        and updates or creates the corresponding `SqlConnection` object in the database. Read-only fields
        (such as ``id``, ``created_at``, ``updated_at``) are excluded from updates. A new `SqlConnection`
        is created inside the same transaction as everything else that apply writes, so that an apply
        that fails leaves no connection behind.

        .. note::

            tags are handled separately because they are of type TaggableManager and
            require a different method to set them.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments (unused).
        :returns: A `SmarterJournaledJsonResponse` with the result of the apply operation.

        :raises SAMBrokerNotReadyError:
            If required data is missing.
        :raises SAMBrokerNotFoundError:
            If the manifest names a password or proxy password Secret that the user can't read.
        :raises SAMBrokerPermissionError:
            If the user may not change the existing `SqlConnection` of that name.
        :raises SAMConnectionBrokerError:
            If saving the model fails or data is invalid.

        .. seealso::

            - :meth:`manifest_to_django_orm`
            - :class:`SqlConnection`
            - :class:`SmarterJournaledJsonResponse`
            - :class:`SmarterJournalCliCommands`
            - :class:`SAMKeys`
            - :class:`SAMMetadataKeys`
            - :class:`SAMSqlConnectionSpecConnectionKeys`

        **Example Usage:**

            .. code-block:: python

                response = broker.apply(request)
                print(response.data)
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
        Return a JSON response for prompt interactions.

        This is not implemented for SQL connections.

        :raises SAMBrokerNotImplementedError:
            Always, as prompt functionality is not supported for SQL connections.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments (unused).
        :returns: Never returns; always raises an error.
        :rtype: SmarterJournaledJsonResponse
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
        Return a JSON response with the manifest data for the current SQL connection.

        This method retrieves the current `SqlConnection` ORM instance, serializes its data (including metadata and status),
        and returns a structured JSON response suitable for API consumers or UI display. It also includes connection status
        such as the connection string and validation result.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments (e.g., name).
        :returns: A `SmarterJournaledJsonResponse` containing the manifest and connection status.

        :raises SAMBrokerNotReadyError:
            If the user is not authenticated or the connection cannot be found.
        :raises SAMConnectionBrokerError:
            If serialization or data transformation fails.

        .. seealso::

            - :class:`SqlConnection`
            - :class:`SAMSqlConnection`
            - :class:`SmarterJournaledJsonResponse`
            - :class:`SAMKeys`
            - :class:`SAMMetadataKeys`
            - :class:`SAMSqlConnectionStatusKeys`

        **Example Usage:**

            .. code-block:: python

                response = broker.describe(request, name="my_connection")
                print(response.data)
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
        """Return the SqlPlugins that use a SqlConnection, and the Database that it was made for.

        :param instance: The SqlConnection.
        :type instance: SqlConnection
        :return: The SqlPlugins whose ``spec.connection`` is the SqlConnection, and the Database.
        :rtype: SAMDependents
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
        """Return the resources that an SqlConnection uses: the Secrets of its password and its proxy's password.

        :param instance: The SqlConnection.
        :type instance: SqlConnection
        :return: Its Secrets.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import SAMKinds
        from smarter.apps.core.secret.models import Secret

        secret_ids = [instance.password_id, instance.proxy_password_id]  # type: ignore[attr-defined]
        return [(SAMKinds.SECRET.value, Secret.objects.filter(pk__in=[pk for pk in secret_ids if pk]))]

    @memoized_dependencies
    def dependencies(self) -> List[SAMDependency]:
        """Return brokers for the SqlPlugins that use this SqlConnection.

        :return: A broker for each SqlPlugin whose ``spec.connection`` is this SqlConnection.
        :rtype: List[SAMDependency]
        """
        return self.dependency_brokers_for(self.connection)

    def delete(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the current SQL connection from the database.

        This method removes the `SqlConnection` ORM instance associated with the current manifest and account.
        If the connection exists, it is deleted from the database and a success response is returned. If no connection
        is found, an error is raised.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments (unused).
        :returns: A `SmarterJournaledJsonResponse` indicating the result of the delete operation.

        :raises SAMBrokerNotReadyError:
            If no connection is found to delete.
        :raises SAMConnectionBrokerError:
            If an error occurs during deletion.

        .. seealso::

            - :meth:`connection`
            - :class:`SqlConnection`
            - :class:`SmarterJournaledJsonResponse`

        **Example Usage:**

            .. code-block:: python

                response = broker.delete(request)
                if response.status == "ok":
                    print("Connection deleted successfully.")
                else:
                    print("Delete failed:", response.data)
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
        Deploy the SQL connection.

        This is not implemented for SQL connections.

        :raises SAMBrokerNotImplementedError:
            Always, as deploy functionality is not supported for SQL connections.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments (unused).
        :returns: Never returns; always raises an error.
        :rtype: SmarterJournaledJsonResponse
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
        Undeploy the SQL connection.

        This is not implemented for SQL connections.

        :raises SAMBrokerNotImplementedError:
            Always, as undeploy functionality is not supported for SQL connections.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments (unused).
        :returns: Never returns; always raises an error.
        :rtype: SmarterJournaledJsonResponse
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
        Retrieve logs for the SQL connection.

        This is not implemented for SQL connections.

        :raises SAMBrokerNotImplementedError:
            Always, as log retrieval is not supported for SQL connections.

        :param request: The Django HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments (unused).
        :param kwargs: Additional keyword arguments (unused).
        :returns: Never returns; always raises an error.
        :rtype: SmarterJournaledJsonResponse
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
