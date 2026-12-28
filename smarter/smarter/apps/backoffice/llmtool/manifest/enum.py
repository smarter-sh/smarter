"""
Enumerations of the keys and values in the manifests of plugins.

The classes of plugin, the values of a manifest's ``metadata.pluginClass``, are smarter-types'
:class:`smarter_types.SAMPluginClasses`.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


###############################################################################
# Enums for describing possible manifest key values
###############################################################################
class SAMPluginCommonSpecSelectorKeyDirectiveValues(SmarterEnumAbstract):
    """The values of ``spec.selector.directive``: when a plugin's tool is offered to the LLM."""

    SEARCHTERMS = "search_terms"
    """When the person's message contains one of the plugin's search terms."""

    ALWAYS = "always"
    """In every prompt."""


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMPluginCommonMetadataKeys(SmarterEnumAbstract):
    """The keys of ``metadata`` that only a plugin's manifest has."""

    PLUGIN_CLASS = "pluginClass"
    """The class of plugin, e.g. ``static``."""


class SAMPluginSpecKeys(SmarterEnumAbstract):
    """
    The keys of ``spec`` in a plugin's manifest.

    Each kind of plugin's own data key, e.g. ``sqlData``, is in smarter-types' table of plugins,
    :meth:`smarter_types.SAMKinds.plugins`, and
    :attr:`smarter.apps.backoffice.llmtool.plugin.base.state.PluginBase.data_key` reads it. ``DATA`` is where the plugin
    base class serializes every plugin's data, before each kind of plugin moves it to its own key.
    """

    SELECTOR = "selector"
    """When the plugin's tool is offered to the LLM."""

    PROMPT = "prompt"
    """The plugin's prompt settings."""

    DATA = "data"
    """The plugin's data."""

    CONNECTION = "connection"
    """The name of the plugin's connection."""


class SAMPluginCommonSpecSelectorKeys(SmarterEnumAbstract):
    """The keys of ``spec.selector`` in a plugin's manifest."""

    DIRECTIVE = "directive"
    """How the plugin is selected."""

    SEARCHTERMS = "searchTerms"
    """The terms that select the plugin."""


class SAMPluginCommonSpecPromptKeys(SmarterEnumAbstract):
    """
    The keys of ``spec.prompt`` in a plugin's manifest.

    They are a plugin's prompt settings, which :class:`~smarter.apps.backoffice.llmtool.models.PluginPrompt` stores.
    """

    PROVIDER = "provider"
    """The LLM provider."""

    SYSTEMROLE = "systemRole"
    """The system prompt."""

    MODEL = "model"
    """The LLM."""

    TEMPERATURE = "temperature"
    """The sampling temperature."""

    MAXTOKENS = "maxTokens"
    """The most tokens in the LLM's answer."""


class SAMStaticPluginSpecDataKeys(SmarterEnumAbstract):
    """The keys of ``spec.data`` in a StaticPlugin manifest."""

    STATIC = "staticData"
    """The data that the plugin returns."""


class SAMSqlPluginSpecDataKeys(SmarterEnumAbstract):
    """The keys that hold the data of a SqlPlugin."""

    DESCRIPTION = "description"
    """What the plugin returns."""

    SQL = "sqlData"
    """The plugin's query, and its parameters."""


###############################################################################
# ApiConnection Spec keys
###############################################################################
class SAMApiConnectionSpecKeys(SmarterEnumAbstract):
    """The keys of ``spec`` in an ApiConnection manifest."""

    CONNECTION = "connection"
    """The connection's settings."""


class SAMApiConnectionSpecConnectionKeys(SmarterEnumAbstract):
    """
    The keys of ``spec.connection`` in an ApiConnection manifest.

    Secrets are given by name, never by value.
    """

    BASE_URL = "baseUrl"
    """The start of the api's urls."""

    API_KEY = "apiKey"
    """The name of the Secret with the api's key."""

    AUTH_METHOD = "authMethod"
    """How requests authenticate."""

    TIMEOUT = "timeout"
    """How long a request may take, in seconds."""

    PROXY_PROTOCOL = "proxyProtocol"
    """The proxy's protocol."""

    PROXY_HOST = "proxyHost"
    """The proxy's host."""

    PROXY_PORT = "proxyPort"
    """The proxy's port."""

    PROXY_USERNAME = "proxyUsername"
    """The proxy's user."""

    PROXY_PASSWORD = "proxyPassword"
    """The name of the Secret with the proxy's password."""


class SAMApiConnectionStatusKeys(SmarterEnumAbstract):
    """The keys of ``status`` in an ApiConnection manifest."""

    CONNECTION_STRING = "connection_string"
    """The connection, as one string."""

    IS_VALID = "is_valid"
    """Whether the connection works."""


###############################################################################
# SqlConnection Spec keys
###############################################################################
class SAMSqlConnectionSpecKeys(SmarterEnumAbstract):
    """The keys of ``spec`` in a SqlConnection manifest."""

    CONNECTION = "connection"
    """The connection's settings."""


class SAMSqlConnectionSpecConnectionKeys(SmarterEnumAbstract):
    """
    The keys of ``spec.connection`` in a SqlConnection manifest.

    Secrets are given by name, never by value.
    """

    DB_ENGINE = "dbEngine"
    """The kind of database."""

    AUTHENTICATION_METHOD = "authenticationMethod"
    """How the connection authenticates."""

    TIMEOUT = "timeout"
    """How long connecting may take, in seconds."""

    DESCRIPTION = "description"
    """What the database has."""

    USE_SSL = "useSsl"
    """Whether the connection uses SSL."""

    SSL_CERT = "sslCert"
    """The client's SSL certificate."""

    SSL_KEY = "sslKey"
    """The key of the client's SSL certificate."""

    SSL_CA = "sslCa"
    """The certificate authority of the server's SSL certificate."""

    HOSTNAME = "hostname"
    """The database server's host."""

    PORT = "port"
    """The database server's port."""

    DATABASE = "database"
    """The database's name."""

    USERNAME = "username"
    """The database user."""

    PASSWORD = "password"
    """The name of the Secret with the database user's password."""

    POOL_SIZE = "poolSize"
    """The size of the connection pool."""

    MAX_OVERFLOW = "maxOverflow"
    """How many connections there can be beyond the pool's size."""

    PROXY_PROTOCOL = "proxyProtocol"
    """The proxy's protocol."""

    PROXY_HOST = "proxyHost"
    """The proxy's host."""

    PROXY_PORT = "proxyPort"
    """The proxy's port."""

    PROXY_USERNAME = "proxyUsername"
    """The proxy's user."""

    PROXY_PASSWORD = "proxyPassword"
    """The name of the Secret with the proxy's password."""

    SSH_KNOWN_HOSTS = "sshKnownHosts"
    """The known hosts of a connection over SSH."""


class SAMSqlConnectionStatusKeys(SmarterEnumAbstract):
    """The keys of ``status`` in a SqlConnection manifest."""

    CONNECTION_STRING = "connection_string"
    """The connection, as one string."""

    IS_VALID = "is_valid"
    """Whether the connection works."""
