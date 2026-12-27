"""Enumerations of the keys and values in the manifests of connections."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


###############################################################################
# ApiConnection Spec keys
###############################################################################
class SAMApiConnectionSpecKeys(SmarterEnumAbstract):
    """The keys of ``spec`` in an ApiConnection manifest."""

    CONNECTION = "connection"


class SAMApiConnectionSpecConnectionKeys(SmarterEnumAbstract):
    """The keys of ``spec.connection`` in an ApiConnection manifest."""

    BASE_URL = "baseUrl"
    API_KEY = "apiKey"
    AUTH_METHOD = "authMethod"
    TIMEOUT = "timeout"
    PROXY_PROTOCOL = "proxyProtocol"
    PROXY_HOST = "proxyHost"
    PROXY_PORT = "proxyPort"
    PROXY_USERNAME = "proxyUsername"
    PROXY_PASSWORD = "proxyPassword"


class SAMApiConnectionStatusKeys(SmarterEnumAbstract):
    """The keys of ``status`` in an ApiConnection manifest."""

    CONNECTION_STRING = "connection_string"
    IS_VALID = "is_valid"


###############################################################################
# SqlConnection Spec keys
###############################################################################
class SAMSqlConnectionSpecKeys(SmarterEnumAbstract):
    """The keys of ``spec`` in a SqlConnection manifest."""

    CONNECTION = "connection"


class SAMSqlConnectionSpecConnectionKeys(SmarterEnumAbstract):
    """The keys of ``spec.connection`` in a SqlConnection manifest."""

    DB_ENGINE = "dbEngine"
    AUTHENTICATION_METHOD = "authenticationMethod"
    TIMEOUT = "timeout"
    DESCRIPTION = "description"
    USE_SSL = "useSsl"
    SSL_CERT = "sslCert"
    SSL_KEY = "sslKey"
    SSL_CA = "sslCa"
    HOSTNAME = "hostname"
    PORT = "port"
    DATABASE = "database"
    USERNAME = "username"
    PASSWORD = "password"
    POOL_SIZE = "poolSize"
    MAX_OVERFLOW = "maxOverflow"
    PROXY_PROTOCOL = "proxyProtocol"
    PROXY_HOST = "proxyHost"
    PROXY_PORT = "proxyPort"
    PROXY_USERNAME = "proxyUsername"
    PROXY_PASSWORD = "proxyPassword"
    SSH_KNOWN_HOSTS = "sshKnownHosts"


class SAMSqlConnectionStatusKeys(SmarterEnumAbstract):
    """The keys of ``status`` in a SqlConnection manifest."""

    CONNECTION_STRING = "connection_string"
    IS_VALID = "is_valid"
