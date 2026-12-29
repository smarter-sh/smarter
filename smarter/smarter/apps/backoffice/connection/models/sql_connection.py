"""
The SqlConnection model: the address, login and TLS settings of a SQL database, and the queries that run on it.

The model prepares each query and reports its result. The query itself is run by
:func:`~smarter.apps.backoffice.connection.execution.execute_sql_call`, which doesn't use Smarter's own database and can
therefore run in the tool worker (ADR-038).
"""

from http import HTTPStatus
from typing import Optional, Union

import requests
from django.core.exceptions import ImproperlyConfigured
from django.core.validators import MinValueValidator
from django.db import DatabaseError, models
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.utils import ConnectionHandler

from smarter.apps.backoffice.connection.execution import (
    SqlChange,
    SqlToolCall,
    SshTunnelSettings,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.enum import (
    DEFAULT_PORTS,
    DbEngines,
    DBMSAuthenticationMethods,
)
from smarter.apps.backoffice.connection.signals import (
    sql_connection_attempted,
    sql_connection_failed,
    sql_connection_query_attempted,
    sql_connection_query_failed,
    sql_connection_query_success,
    sql_connection_success,
    sql_connection_validated,
)
from smarter.apps.backoffice.connection.ssh import (
    DEFAULT_SSH_PORT,
    LOOPBACK,
    SshTunnel,
    SshTunnelError,
)
from smarter.apps.backoffice.connection.tls import driver_options, is_pem, pem_error
from smarter.apps.backoffice.llmtool.end_user import redact_user_id
from smarter.apps.backoffice.llmtool.runner import ToolCallResult, get_tool_runner
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import to_snake_case
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .connection_base import ConnectionBase

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CONNECTION_LOGGING])


class SqlConnection(ConnectionBase):
    """
    A SQL database that Smarter can query: its address, and how Smarter connects and signs in to it.

    SqlPlugins refer to a SqlConnection. The plugin supplies the SQL, and the connection runs it:

    .. code-block:: python

        connection = SqlConnection.objects.with_read_permission_for(user).get(name="stackademy_sql")
        connection.execute_query("SELECT name FROM courses", limit=2)  # '[{"name": "..."}, {"name": "..."}]'

    **Two ways to connect**

    - :meth:`execute_query` and :meth:`execute_change` pass the query to the tool runner, which may run it in the tool
      worker, a process without access to Smarter's own database (ADR-038). Each query opens a connection and closes it.
      Plugins use this way.
    - :attr:`connection` opens a Django database connection in the current process, which stays open until
      :meth:`close`. Use the model as a context manager, so that it is always closed.

    **Authentication.** :attr:`authentication_method` decides how the database is reached:

    - ``tcpip`` and ``none`` connect directly.
    - ``tcpip_ssh`` connects through an SSH server, which the ``proxy_*`` fields describe. See
      :mod:`smarter.apps.backoffice.connection.ssh`.
    - ``ldap_user_pwd`` connects directly, and adds ``authentication: LDAP`` to the driver's options.

    **Signals.** Each attempt, success and failure sends a signal. See
    :mod:`smarter.apps.backoffice.connection.signals`.

    .. note::

        :attr:`pool_size` and :attr:`max_overflow` are stored, but have no effect: Smarter doesn't pool these
        connections. The only database driver that Smarter installs is PyMySQL, for MySQL and MariaDB.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "SQL Connection"
        verbose_name_plural = "SQL Connections"

    _connection: Optional[BaseDatabaseWrapper] = None
    """The open database connection, or None.

    :attr:`connection` sets it, and :meth:`close` clears it.
    """

    _tunnel: Optional[SshTunnel] = None
    """The SSH tunnel of the open database connection, or None if it has none."""

    connected: Optional[bool] = None
    """
    Whether the most recent query reached the database and signed in to it, even if the query itself then failed.

    It is None until a query has run. It isn't stored in the database.
    """

    def __enter__(self) -> "SqlConnection":
        """
        Return the connection, for use in a ``with`` block, which closes its database connection at the end.

        .. code-block:: python

            with SqlConnection.objects.get(name="my_database") as sql_connection:
                sql_connection.connection.cursor().execute("SELECT 1;")

        :returns: This SqlConnection. The database connection is opened when :attr:`connection` is first read.
        """
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        """
        Close the database connection at the end of a ``with`` block.

        An exception raised in the block propagates.

        :param exc_type: The type of the exception raised in the block, or None.
        :param exc_value: The exception, or None.
        :param traceback: Its traceback, or None.
        """
        self.close()

    TEST_QUERY = "SELECT 1"
    """The query with which :meth:`test_connection` tests that the database can be reached."""

    DBMS_DEFAULT_TIMEOUT = 30
    """The value of :attr:`timeout` for a connection that doesn't set it, in seconds."""
    DBMS_CHOICES = [
        (DbEngines.MYSQL.value, DbEngines.MYSQL.value),
        (DbEngines.POSTGRES.value, DbEngines.POSTGRES.value),
        (DbEngines.SQLITE.value, DbEngines.SQLITE.value),
        (DbEngines.ORACLE.value, DbEngines.ORACLE.value),
        (DbEngines.MSSQL.value, DbEngines.MSSQL.value),
        (DbEngines.SYBASE.value, DbEngines.SYBASE.value),
    ]
    """
    The choices of :attr:`db_engine`, which are Django database backends.

    The values are those of :class:`~smarter.apps.backoffice.connection.manifest.models.sql_connection.enum.DbEngines`.
    """
    DBMS_AUTHENITCATION_METHODS = [
        (DBMSAuthenticationMethods.NONE.value, "None"),
        (DBMSAuthenticationMethods.TCPIP.value, "Standard TCP/IP"),
        (DBMSAuthenticationMethods.TCPIP_SSH.value, "Standard TCP/IP over SSH"),
        (DBMSAuthenticationMethods.LDAP_USER_PWD.value, "LDAP User/Password"),
    ]
    """
    The authentication methods, each with a descriptive label.

    :attr:`authentication_method` takes its choices from
    :meth:`DBMSAuthenticationMethods.choices() <smarter.apps.backoffice.connection.manifest.models.sql_connection.enum.DBMSAuthenticationMethods.choices>`
    instead.
    """
    db_engine = models.CharField(
        help_text="The type of database management system. Example: 'MariaDB', 'PostgreSQL', 'MS SQL Server', 'Oracle'.",
        default=DbEngines.MYSQL.value,
        max_length=255,
        choices=DBMS_CHOICES,
        blank=True,
        null=True,
    )
    """The Django database backend, e.g. ``django.db.backends.mysql``."""
    authentication_method = models.CharField(
        help_text="The authentication method to use for the connection. Example: 'Standard TCP/IP', 'Standard TCP/IP over SSH', 'LDAP User/Password'.",
        max_length=255,
        choices=DBMSAuthenticationMethods.choices(),
        default=DBMSAuthenticationMethods.TCPIP.value,
    )
    """How the database is reached, e.g. ``tcpip`` or ``tcpip_ssh``.

    See the class's description.
    """
    timeout = models.IntegerField(
        help_text="The timeout for the database connection in seconds. Default is 30 seconds.",
        default=DBMS_DEFAULT_TIMEOUT,
        validators=[MinValueValidator(1)],
        blank=True,
    )
    """The number of seconds to wait for the database: to connect and, on MySQL and PostgreSQL, for a query to finish."""

    # SSL/TLS fields
    use_ssl = models.BooleanField(
        default=False, help_text="Whether to use SSL/TLS for the connection.", blank=True, null=True
    )
    """Whether the connection to the database is encrypted with TLS."""
    ssl_cert = models.TextField(
        blank=True, null=True, help_text="The client's SSL certificate, PEM content, if the server requires one."
    )
    """The client's certificate, as PEM content, if the database requires one.

    Never a file path.
    """

    ssl_key = models.TextField(blank=True, null=True, help_text="The client certificate's key, PEM content.")
    """The key of the client's certificate, as PEM content.

    Never a file path.
    """

    ssl_ca = models.TextField(
        blank=True,
        null=True,
        help_text="The Certificate Authority (CA) certificate, PEM content, that verifies the server.",
    )
    """
    The certificate of the authority (CA) that signed the database's certificate, as PEM content.

    If it is empty, the database's certificate is verified against the CAs of the operating system.
    """

    # connection fields
    hostname = models.CharField(
        max_length=255, help_text="The remote host of the SQL connection. Should be a valid internet domain name."
    )
    """The host of the database.

    With ``tcpip_ssh``, it is the host as the SSH server reaches it, e.g. ``127.0.0.1``.
    """
    port = models.IntegerField(
        default=3306, help_text="The port of the SQL connection. example: 3306 for MariaDB.", blank=True, null=True
    )
    """The port of the database.

    If it is empty, :attr:`database_port` supplies the usual port of the engine.
    """
    database = models.CharField(max_length=255, help_text="The name of the database to connect to.")
    """The name of the database."""
    username = models.CharField(max_length=255, blank=True, null=True, help_text="The database username.")
    """The username with which Smarter signs in to the database."""
    password = models.ForeignKey(
        Secret,
        on_delete=models.CASCADE,
        related_name="sql_connections_password",
        help_text="The password for authentication, if required.",
        blank=True,
        null=True,
    )
    """The Secret that holds the password, or None.

    Deleting the Secret deletes the connection.
    """
    pool_size = models.IntegerField(default=5, help_text="The size of the connection pool.", blank=True, null=True)
    """The number of connections to keep open.

    It has no effect: Smarter doesn't pool these connections.
    """
    max_overflow = models.IntegerField(
        default=10,
        help_text="The maximum number of connections to allow beyond the pool size.",
        validators=[MinValueValidator(1)],
        blank=True,
        null=True,
    )
    """The number of connections beyond :attr:`pool_size`.

    It has no effect.
    """

    # Proxy fields
    proxy_protocol = models.CharField(
        max_length=10,
        choices=[("http", "HTTP"), ("https", "HTTPS"), ("socks", "SOCKS")],
        default="http",
        help_text="The protocol to use for the proxy connection.",
        blank=True,
        null=True,
    )
    """The protocol of the proxy.

    Only :meth:`test_proxy` uses it, and a manifest can't set it.
    """
    proxy_host = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="The remote host of the SQL proxy connection. Should be a valid internet domain name.",
    )
    """The host of the SSH server, for ``tcpip_ssh``.

    The other authentication methods ignore it.
    """
    proxy_port = models.IntegerField(blank=True, null=True, help_text="The port of the SQL proxy connection.")
    """The port of the SSH server, for ``tcpip_ssh``.

    If it is empty, port 22 is used.
    """
    proxy_username = models.CharField(
        max_length=255, blank=True, null=True, help_text="The username for the proxy connection."
    )
    """The username with which Smarter signs in to the SSH server."""
    proxy_password = models.ForeignKey(
        Secret,
        on_delete=models.CASCADE,
        related_name="sql_connections_proxy_password",
        help_text="The API key for authentication, if required.",
        blank=True,
        null=True,
    )
    """The Secret that holds the password for the SSH server.

    Deleting the Secret deletes the connection.
    """
    ssh_known_hosts = models.TextField(
        blank=True,
        null=True,
        help_text="The known_hosts file content for verifying SSH connections. Usually comes from ~/.ssh/known_hosts.",
    )
    """
    The host keys of the SSH server, in the format of ``~/.ssh/known_hosts``.

    ``tcpip_ssh`` requires it: a server whose key isn't listed is refused. To obtain it, run ``ssh-keyscan``.
    """

    @property
    def database_port(self) -> int:
        """
        Return the port to which Smarter connects: :attr:`port`, or the usual port of the engine if that is empty.

        .. code-block:: python

            SqlConnection(db_engine="django.db.backends.postgresql", port=None).database_port  # 5432

        :returns: The port. For SQLite, which ignores it, and for an unknown engine, it is MySQL's.
        """
        if self.port:
            return self.port
        engine = self.db_engine or DbEngines.MYSQL.value
        mysql_port = DEFAULT_PORTS[DbEngines.MYSQL.value]
        return DEFAULT_PORTS.get(engine, mysql_port)

    @property
    def connection(self) -> Optional[BaseDatabaseWrapper]:
        """
        Return the open database connection, and open one first if necessary.

        The connection is opened in the current process, not by the tool runner. It stays open until :meth:`close`.

        :returns: Django's database connection, or None if the database can't be reached or refuses the login.
        :raises SmarterValueError: If the authentication method isn't supported.
        """
        if self._connection:
            return self._connection
        self._connection = self.get_connection()
        return self._connection

    @property
    def db_options(self) -> SmarterDictType:
        """
        Return the options of the database connection: its timeouts, TLS certificates and LDAP setting.

        - The timeouts are :attr:`timeout`, under the names that the driver uses. MySQL has ``connect_timeout``,
          ``read_timeout`` and ``write_timeout``. PostgreSQL has ``connect_timeout`` and a ``statement_timeout``.
          Without them, PyMySQL waits forever for a reply, and a slow query occupies the request's thread for as long as
          it runs. Other engines get none.
        - ``ssl``, if :attr:`use_ssl` is True, contains the certificates as PEM content.
          :func:`~smarter.apps.backoffice.connection.tls.driver_options` converts them to the driver's own form.
        - ``authentication`` is ``LDAP`` if the authentication method is ``ldap_user_pwd``.

        .. code-block:: python

            # a MySQL connection without TLS.
            sql_connection.db_options  # {"connect_timeout": 30, "read_timeout": 30, "write_timeout": 30}

        :returns: The options. They can be converted to JSON, so that a tool call can carry them to the tool worker.
        """
        retval: SmarterDictType = {}
        timeout = self.timeout or self.DBMS_DEFAULT_TIMEOUT
        if self.db_engine == DbEngines.MYSQL.value:
            retval.update({"connect_timeout": timeout, "read_timeout": timeout, "write_timeout": timeout})
        elif self.db_engine == DbEngines.POSTGRES.value:
            retval.update({"connect_timeout": timeout, "options": f"-c statement_timeout={timeout * 1000}"})
        if self.use_ssl:
            retval["ssl"] = {
                "ca": self.ssl_ca,
                "cert": self.ssl_cert,
                "key": self.ssl_key,
            }
        if self.authentication_method == "ldap_user_pwd":
            retval["authentication"] = "LDAP"
        return retval

    @property
    def django_db_connection(self) -> SmarterDictType:
        """
        Return the connection as an entry of Django's ``DATABASES`` setting.

        The keys are ``ENGINE``, ``NAME``, ``USER``, ``PASSWORD``, ``HOST``, ``PORT`` and ``OPTIONS``. See `Django's
        documentation <https://docs.djangoproject.com/en/6.0/ref/settings/#databases>`_.

        .. warning::

            ``PASSWORD`` is the decrypted password. Never log the result.

        :returns: The settings.
        :raises SqlConnectionTlsError: If the TLS certificates aren't valid.
        """
        retval = {
            "ENGINE": self.db_engine,
            "NAME": self.database,
            "USER": self.username,
            "PASSWORD": self.password.get_secret() if self.password else None,
            "HOST": self.hostname,
            "PORT": str(self.database_port),
            "OPTIONS": driver_options(self.db_engine, self.db_options),
        }
        return retval

    @property
    def connection_string(self) -> str:
        """
        Return a url that describes the connection, with the password masked.

        See :meth:`get_connection_string`.

        :returns: The connection string.
        """
        return self.get_connection_string()

    def connect_tcpip(self) -> Optional[BaseDatabaseWrapper]:
        """
        Open a direct connection to the database, for the authentication methods ``tcpip`` and ``none``.

        Sends ``sql_connection_attempted``, then ``sql_connection_success`` or ``sql_connection_failed``.

        :returns: Django's database connection, or None if the database can't be reached or refuses the login.
        """
        sql_connection_attempted.send(sender=self.__class__, connection=self)
        try:
            connection_handler = ConnectionHandler({"default": self.django_db_connection})
            db_wrapper = connection_handler["default"]
            db_wrapper.ensure_connection()
            if db_wrapper.is_usable():
                sql_connection_success.send(sender=self.__class__, connection=self)
                return db_wrapper  # type: ignore[return-value]
            else:
                msg = "Failed to establish TCP/IP connection: No connection object found."
                sql_connection_failed.send(sender=self.__class__, connection=self, error=msg)
                return None
        except (DatabaseError, ImproperlyConfigured) as e:
            sql_connection_failed.send(sender=self.__class__, connection=self, error=str(e))
            return None

    def ssh_tunnel_settings(self) -> Optional[SshTunnelSettings]:
        """
        Return the SSH tunnel's settings, with its password decrypted, or None if the connection doesn't use one.

        For ``tcpip_ssh``, ``proxy_host`` and ``proxy_port`` (22 when unset) are the SSH server,
        ``proxy_username`` and ``proxy_password`` its login, and ``ssh_known_hosts`` its host keys.
        ``hostname`` and ``port`` are the database, as the SSH server reaches it. See
        :mod:`smarter.apps.backoffice.connection.ssh`.

        :returns: The settings, or None.
        :raises SmarterValueError: If the connection uses SSH, but has no ``proxy_host``.
        """
        if self.authentication_method != DBMSAuthenticationMethods.TCPIP_SSH.value:
            return None
        if not self.proxy_host:
            raise SmarterValueError(f"SqlConnection {self.name} uses tcpip_ssh, but has no proxyHost, its SSH server.")
        password = None
        if self.proxy_password:
            password = self.proxy_password.get_secret(update_last_accessed=False)
        settings = SshTunnelSettings(
            host=self.proxy_host,
            port=self.proxy_port or DEFAULT_SSH_PORT,
            username=self.proxy_username,
            password=password,
            known_hosts=self.ssh_known_hosts,
        )
        return settings

    def connect_tcpip_ssh(self) -> Optional[BaseDatabaseWrapper]:
        """
        Open a connection to the database through an SSH tunnel, for the authentication method ``tcpip_ssh``.

        An :class:`~smarter.apps.backoffice.connection.ssh.SshTunnel` forwards a port of this machine to the database,
        and the database driver connects to that port. The tunnel stays open for as long as the connection, and
        :meth:`close` closes both. If the host key of the SSH server isn't in :attr:`ssh_known_hosts`, the server is
        refused.

        Sends ``sql_connection_attempted``, then ``sql_connection_success`` or ``sql_connection_failed``.

        :returns: Django's database connection, or None if the SSH server or the database can't be reached or refuses
            the login.
        """
        sql_connection_attempted.send(sender=self.__class__, connection=self)
        try:
            ssh = self.ssh_tunnel_settings()
            if ssh is None:
                return None
            tunnel = SshTunnel(
                ssh_host=ssh.host,
                ssh_port=ssh.port,
                username=ssh.username,
                password=ssh.password,
                known_hosts=ssh.known_hosts,
                remote_host=self.hostname,
                remote_port=self.database_port,
                timeout=self.timeout or self.DBMS_DEFAULT_TIMEOUT,
            )
            tunnel.open()
        except (SshTunnelError, SmarterValueError) as e:
            sql_connection_failed.send(sender=self.__class__, connection=self, stage="SSH connection", error=str(e))
            return None
        settings = self.django_db_connection
        settings["HOST"] = LOOPBACK
        settings["PORT"] = str(tunnel.local_port)
        try:
            connection_handler = ConnectionHandler({"default": settings})
            tcpip_ssh_connection: BaseDatabaseWrapper = connection_handler["default"]
            tcpip_ssh_connection.ensure_connection()
        except (DatabaseError, ImproperlyConfigured) as e:
            tunnel.close()
            sql_connection_failed.send(sender=self.__class__, connection=self, stage="SSH connection", error=str(e))
            return None
        self._tunnel = tunnel
        sql_connection_success.send(sender=self.__class__, connection=self)
        return tcpip_ssh_connection

    def connect_ldap_user_pwd(self) -> Optional[BaseDatabaseWrapper]:
        """
        Open a direct connection to a database that verifies the username and password with LDAP.

        It differs from :meth:`connect_tcpip` in the ``authentication`` option that :attr:`db_options` adds, and in that
        it reports any exception as a failed connection.

        Sends ``sql_connection_attempted``, then ``sql_connection_success`` or ``sql_connection_failed``.

        :returns: Django's database connection, or None if the database can't be reached or refuses the login.
        """
        try:
            # Example: Customize the connection string for LDAP authentication
            sql_connection_attempted.send(sender=self.__class__, connection=self)
            connection_handler = ConnectionHandler({"default": self.django_db_connection})
            ldap_user_pwd_connection: BaseDatabaseWrapper = connection_handler["default"]
            ldap_user_pwd_connection.ensure_connection()
            sql_connection_success.send(sender=self.__class__, connection=self)
            return ldap_user_pwd_connection
        # pylint: disable=W0718
        except Exception as e:
            sql_connection_failed.send(
                sender=self.__class__, connection=self, stage="LDAP user/password connection", error=str(e)
            )
            return None

    def test_connection(self) -> bool:
        """
        Test whether the database can be reached and accepts the credentials.

        The test is a query, :attr:`TEST_QUERY`, which the tool runner executes like any other. It therefore connects
        from the same place as the plugins' queries do. Where the tool worker is enabled, the app's own pods may be
        unable to reach the database (ADR-038).

        :meth:`validate` calls it whenever the connection is saved.

        :returns: True if the connection was established, even if the database then refused the query. False otherwise.
        """
        result = self.run_sql(self.TEST_QUERY)
        return result is not None

    def get_connection(self) -> Optional[BaseDatabaseWrapper]:
        """
        Open a new database connection with the connection's authentication method.

        Read :attr:`connection` instead, which reuses the open connection, and which :meth:`close` can close.

        :returns: Django's database connection, or None if the database can't be reached or refuses the login.
        :raises SmarterValueError: If the authentication method isn't supported.
        """
        if self.authentication_method == DBMSAuthenticationMethods.NONE.value:
            retval = self.connect_tcpip()
        elif self.authentication_method == DBMSAuthenticationMethods.TCPIP.value:
            retval = self.connect_tcpip()
        elif self.authentication_method == DBMSAuthenticationMethods.TCPIP_SSH.value:
            retval = self.connect_tcpip_ssh()
        elif self.authentication_method == DBMSAuthenticationMethods.LDAP_USER_PWD.value:
            retval = self.connect_ldap_user_pwd()
        else:
            raise SmarterValueError(f"Unsupported authentication method: {self.authentication_method}")

        if isinstance(retval, BaseDatabaseWrapper):
            return retval
        else:
            logger.error(
                "Failed to establish a database connection using method: %s. Got return type of %s",
                self.authentication_method,
                type(retval),
            )
            return None

    def close(self):
        """
        Close the database connection, and its SSH tunnel, if they are open.

        An error while the database connection is closed is logged and not raised.
        """
        if self._connection:
            try:
                self._connection.close()
            # pylint: disable=W0718
            except Exception as e:
                logger.error("Failed to close the database connection: %s", e)
            self._connection = None
        if self._tunnel is not None:
            self._tunnel.close()
            self._tunnel = None

    def tool_call(self, sql: str, writes: bool = False) -> SqlToolCall:
        """
        Resolve a query into a :class:`~smarter.apps.backoffice.connection.execution.SqlToolCall`, for the tool runner.

        :param sql: The final SQL.
        :param writes: Whether it changes rows.
        :returns: The call, with the database's password, and the SSH tunnel's, decrypted.
        :raises SmarterValueError: If the connection uses SSH, but has no SSH server.
        """
        password = None
        if self.password:
            password = self.password.get_secret()
        call = SqlToolCall(
            engine=self.db_engine or "",
            database=self.database,
            username=self.username,
            password=password,
            host=self.hostname,
            port=self.database_port,
            options=self.db_options,
            ssh=self.ssh_tunnel_settings(),
            sql=sql,
            writes=writes,
            timeout=self.timeout or self.DBMS_DEFAULT_TIMEOUT,
        )
        return call

    def run_sql(self, sql: str, writes: bool = False) -> Optional[ToolCallResult]:
        """
        Run SQL with the tool runner, and report with signals whether the database was reached.

        Sets :attr:`connected`.

        :param sql: The final SQL.
        :param writes: Whether it changes rows.
        :returns: The result, the query's rows or the database's error, or None if the database
            couldn't be reached or refused the login.
        """
        self.connected = None
        sql_connection_attempted.send(sender=self.__class__, connection=self)
        try:
            call = self.tool_call(sql, writes)
        except SmarterValueError as e:
            self.connected = False
            sql_connection_failed.send(sender=self.__class__, connection=self, error=str(e))
            return None
        result = get_tool_runner().run(call)
        if result.failure is not None:
            self.connected = False
            sql_connection_failed.send(sender=self.__class__, connection=self, error=result.failure)
            return None
        self.connected = True
        sql_connection_success.send(sender=self.__class__, connection=self)
        return result

    def execute_query(self, sql: str, limit: Optional[int] = None) -> Union[str, bool]:
        """
        Execute a SQL query and return the results as a JSON string.

        The query is resolved here, in the app, into a
        :class:`~smarter.apps.backoffice.connection.execution.SqlToolCall`, with the passwords read from their
        Smarter Secrets, and executed by the tool runner (:mod:`smarter.apps.backoffice.llmtool.runner`), with
        :func:`~smarter.apps.backoffice.connection.execution.execute_sql_call`, through the SSH tunnel if the
        connection uses one. The signals are sent here, from its result.

        Sets :attr:`connected`, so that a caller can tell a failed connection, such as rejected
        credentials, from a failed query.

        :param sql: The SQL query to execute.
        :param limit: Optional limit on the number of rows to return.
        :returns: JSON string of query results if successful, otherwise False.

        .. warning::

            This method does not perform any SQL injection protection or parameterization.
            It is the caller's responsibility to ensure that the SQL query is safe and properly formatted.

        .. warning::

            This method does not limit the number of rows returned by the query, unless the ``limit``
            parameter is provided. The connection's ``timeout`` limits how long the query runs, on
            MySQL and PostgreSQL. It is the caller's responsibility to ensure that the query is
            efficient and does not return excessive data.
        """
        if limit is not None:
            sql = sql.rstrip(";")  # Remove any trailing semicolon
            sql += f" LIMIT {limit};"
        result = self.run_sql(sql)
        if result is None:
            return False
        # the receivers log the query, which must not name the user of an authenticated chat session.
        loggable_sql = redact_user_id(sql)
        sql_connection_query_attempted.send(sender=self.__class__, connection=self, sql=loggable_sql, limit=limit)
        if result.is_error:
            error = redact_user_id(str(result.value))
            sql_connection_query_failed.send(
                sender=self.__class__, connection=self, sql=loggable_sql, limit=limit, error=error
            )
            return False
        sql_connection_query_success.send(sender=self.__class__, connection=self, sql=loggable_sql, limit=limit)
        return str(result.value)

    def execute_change(self, sql: str) -> SqlChange:
        """
        Execute one statement that inserts, updates or deletes rows, once, and return how many.

        Unlike :meth:`execute_query`, it returns the database's error, because the LLM must not tell a person that
        something was saved when it wasn't.

        :param sql: The statement, with its values already escaped.
        :returns: The number of rows, or the error.
        """
        result = self.run_sql(sql, writes=True)
        if result is None:
            return SqlChange(
                error="The database didn't answer, so it isn't known whether the change was made. Look before trying again."
            )
        # the receivers log the statement, which must not name the user of an authenticated chat session.
        loggable_sql = redact_user_id(sql)
        sql_connection_query_attempted.send(sender=self.__class__, connection=self, sql=loggable_sql, limit=None)
        if result.is_error:
            error = redact_user_id(str(result.value))
            sql_connection_query_failed.send(
                sender=self.__class__, connection=self, sql=loggable_sql, limit=None, error=error
            )
            return SqlChange(error=error)
        sql_connection_query_success.send(sender=self.__class__, connection=self, sql=loggable_sql, limit=None)
        return SqlChange.model_validate_json(str(result.value))

    def test_proxy(self) -> bool:
        """
        Test the proxy by requesting ``https://www.google.com`` through it.

        This makes a network call. It tests an HTTP proxy, not the SSH server of ``tcpip_ssh``. Without a proxy, the
        request is sent directly.

        :returns: True if the response status is 200 or 308, otherwise False.
        """
        proxy_dict: Optional[SmarterDictType] = None
        if self.proxy_protocol is not None and self.proxy_host is not None:
            # proxy_password is a Secret, whose value is the password.
            password = self.proxy_password.get_secret(update_last_accessed=False) if self.proxy_password else None
            userinfo = ""
            if self.proxy_username:
                userinfo = f"{self.proxy_username}:{password}@" if password else f"{self.proxy_username}@"
            proxy_dict = {
                self.proxy_protocol: f"{self.proxy_protocol}://{userinfo}{self.proxy_host}:{self.proxy_port}",
            }
        try:
            response = requests.get("https://www.google.com", proxies=proxy_dict, timeout=self.timeout)
            return response.status_code in [HTTPStatus.OK, HTTPStatus.PERMANENT_REDIRECT]
        except requests.exceptions.RequestException as e:
            logger.error("proxy test connection failed: %s", e)
            return False

    def get_connection_string(self, masked: bool = True) -> str:
        """
        Return a url that describes the connection.

        .. code-block:: python

            sql_connection.get_connection_string()  # "django.db.backends.mysql://user:******@host:3306/dbname"

        .. warning::

            With ``masked=False``, the url contains the decrypted password. Never log it.

        :param masked: Whether to replace the password by asterisks.
        :returns: The connection string.
        """
        password: Optional[str]
        if masked:
            password = "******"
        else:
            password = self.password.get_secret() if self.password else None
        userinfo = f"{self.username}:{password}" if password else self.username
        return f"{self.db_engine}://{userinfo}@{self.hostname}:{self.database_port}/{self.database}"

    def validate(self) -> bool:
        """
        Check the certificates, and test whether the database can be reached.

        ``save()`` calls it, so saving a SqlConnection queries the database. An unreachable database doesn't prevent the
        connection from being saved, but an invalid certificate does. Sends ``sql_connection_validated``.

        :returns: True if the database can be reached and accepts the credentials, otherwise False.
        :raises SmarterValueError: If ``sslCa``, ``sslCert`` or ``sslKey`` isn't PEM content.
        """
        super().validate()
        # the certificates are PEM content, never paths of the platform's own files (#1195).
        for field, value in (("sslCa", self.ssl_ca), ("sslCert", self.ssl_cert), ("sslKey", self.ssl_key)):
            if not is_pem(value):
                raise SmarterValueError(pem_error(field))
        retval = self.test_connection()
        sql_connection_validated.send(sender=self.__class__, connection=self)
        return retval

    def save(self, *args, **kwargs):
        """
        Convert the name to snake_case if necessary, validate the connection, and save it.

        :param args: Positional arguments for Django's ``save()``.
        :param kwargs: Keyword arguments for Django's ``save()``.
        :raises SmarterValueError: If the name isn't a string, or the validation fails. See :meth:`validate`.
        """

        # this should never happen, but the linter complains without it.
        if not isinstance(self.name, str):
            raise SmarterValueError(f"Connection name must be a string but got: {type(self.name)}")

        if not SmarterValidator.is_valid_snake_case(self.name):
            snake_case_name = to_snake_case(self.name)
            logger.warning(
                "name %s was not in snake_case. Converted to snake_case: %s",
                self.name,
                snake_case_name,
            )
            self.name = snake_case_name
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        """
        Return the name and the connection string, with the password masked.

        :returns: The text, or ``unassigned`` if the connection has no name yet.
        """
        return self.name + " - " + self.get_connection_string() if isinstance(self.name, str) else "unassigned"


__all__ = ["SqlConnection"]
