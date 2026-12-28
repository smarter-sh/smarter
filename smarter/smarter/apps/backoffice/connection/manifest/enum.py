"""
The keys of the ``spec`` and ``status`` sections in the manifests of ApiConnections and SqlConnections.

The brokers import their keys from :mod:`smarter.apps.backoffice.llmtool.manifest.enum`, which has enumerations of the
same names. No other code uses the ones in this module.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


###############################################################################
# ApiConnection Spec keys
###############################################################################
class SAMApiConnectionSpecKeys(SmarterEnumAbstract):
    """The keys of ``spec`` in an ApiConnection manifest."""

    CONNECTION = "connection"
    """The settings of the connection.

    See :class:`SAMApiConnectionSpecConnectionKeys`.
    """


class SAMApiConnectionSpecConnectionKeys(SmarterEnumAbstract):
    """
    The keys of ``spec.connection`` in an ApiConnection manifest: the address, authentication and proxy of the API.

    Each is a field of :class:`~smarter.apps.backoffice.connection.manifest.models.api_connection.spec.ApiConnection`.
    """

    BASE_URL = "baseUrl"
    """The root url of the API."""

    API_KEY = "apiKey"
    """The name of the Secret that holds the api key."""

    AUTH_METHOD = "authMethod"
    """How Smarter authenticates to the API."""

    TIMEOUT = "timeout"
    """The number of seconds to wait for a response."""

    PROXY_PROTOCOL = "proxyProtocol"
    """The protocol of the network proxy, ``http`` or ``https``."""

    PROXY_HOST = "proxyHost"
    """The host of the network proxy."""

    PROXY_PORT = "proxyPort"
    """The port of the network proxy."""

    PROXY_USERNAME = "proxyUsername"
    """The username for the network proxy."""

    PROXY_PASSWORD = "proxyPassword"
    """The name of the Secret that holds the password for the network proxy."""


class SAMApiConnectionStatusKeys(SmarterEnumAbstract):
    """
    The keys that ``status`` had in an ApiConnection manifest.

    The current ``status`` has neither. It reports the account, the username, the record locator and the dates.
    """

    CONNECTION_STRING = "connection_string"
    """The connection string, with its credentials masked."""

    IS_VALID = "is_valid"
    """Whether the connection works."""


###############################################################################
# SqlConnection Spec keys
###############################################################################
class SAMSqlConnectionSpecKeys(SmarterEnumAbstract):
    """The keys of ``spec`` in a SqlConnection manifest."""

    CONNECTION = "connection"
    """The settings of the connection.

    See :class:`SAMSqlConnectionSpecConnectionKeys`.
    """


class SAMSqlConnectionSpecConnectionKeys(SmarterEnumAbstract):
    """
    The keys of ``spec.connection`` in a SqlConnection manifest: the address, login and TLS settings, for example.

    Each, except ``description`` and ``proxyProtocol``, is a field of
    :class:`~smarter.apps.backoffice.connection.manifest.models.sql_connection.spec.Connection`.
    """

    DB_ENGINE = "dbEngine"
    """The Django database backend."""

    AUTHENTICATION_METHOD = "authenticationMethod"
    """How the database is reached: directly, over SSH, or with LDAP."""

    TIMEOUT = "timeout"
    """The number of seconds to wait for the database."""

    DESCRIPTION = "description"
    """The description of the connection.

    The current manifest has it in ``metadata``, not here.
    """

    USE_SSL = "useSsl"
    """Whether the connection is encrypted with TLS."""

    SSL_CERT = "sslCert"
    """The client's certificate, as PEM content."""

    SSL_KEY = "sslKey"
    """The key of the client's certificate, as PEM content."""

    SSL_CA = "sslCa"
    """The certificate of the authority that signed the database's certificate, as PEM content."""

    HOSTNAME = "hostname"
    """The host of the database."""

    PORT = "port"
    """The port of the database."""

    DATABASE = "database"
    """The name of the database."""

    USERNAME = "username"
    """The username for the database."""

    PASSWORD = "password"
    """The name of the Secret that holds the password for the database."""

    POOL_SIZE = "poolSize"
    """The number of connections to keep open.

    It has no effect.
    """

    MAX_OVERFLOW = "maxOverflow"
    """The number of connections beyond ``poolSize``.

    It has no effect.
    """

    PROXY_PROTOCOL = "proxyProtocol"
    """The protocol of the proxy.

    The current manifest of a SqlConnection has no such field.
    """

    PROXY_HOST = "proxyHost"
    """The host of the SSH server."""

    PROXY_PORT = "proxyPort"
    """The port of the SSH server."""

    PROXY_USERNAME = "proxyUsername"
    """The username for the SSH server."""

    PROXY_PASSWORD = "proxyPassword"
    """The name of the Secret that holds the password for the SSH server."""

    SSH_KNOWN_HOSTS = "sshKnownHosts"
    """The host keys of the SSH server, in the format of ``known_hosts``."""


class SAMSqlConnectionStatusKeys(SmarterEnumAbstract):
    """
    The keys that ``status`` had in a SqlConnection manifest.

    The current ``status`` has neither. It reports the account, the username, the record locator and the dates.
    """

    CONNECTION_STRING = "connection_string"
    """The connection string, with the password masked."""

    IS_VALID = "is_valid"
    """Whether the connection works."""
