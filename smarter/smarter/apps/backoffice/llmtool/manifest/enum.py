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

    # Smarter handler applied key word search
    SEARCHTERMS = "search_terms"

    # Plugin is always selected, for every prompt request
    ALWAYS = "always"


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMPluginCommonMetadataKeys(SmarterEnumAbstract):
    """The keys of ``metadata`` that only a plugin's manifest has."""

    PLUGIN_CLASS = "pluginClass"


class SAMPluginSpecKeys(SmarterEnumAbstract):
    """
    The keys of ``spec`` in a plugin's manifest.

    Each kind of plugin's own data key, e.g. ``sqlData``, is in smarter-types' table of plugins,
    :meth:`smarter_types.SAMKinds.plugins`, and :attr:`smarter.apps.backoffice.llmtool.plugin.base.state.PluginBase.data_key`
    reads it. ``DATA`` is where the plugin base class serializes every plugin's data, before each kind of plugin
    moves it to its own key.
    """

    SELECTOR = "selector"
    PROMPT = "prompt"
    DATA = "data"
    CONNECTION = "connection"


class SAMPluginCommonSpecSelectorKeys(SmarterEnumAbstract):
    """The keys of ``spec.selector`` in a plugin's manifest."""

    DIRECTIVE = "directive"
    SEARCHTERMS = "searchTerms"


class SAMPluginCommonSpecPromptKeys(SmarterEnumAbstract):
    """The keys of ``spec.prompt`` in a plugin's manifest."""

    PROVIDER = "provider"
    SYSTEMROLE = "systemRole"
    MODEL = "model"
    TEMPERATURE = "temperature"
    MAXTOKENS = "maxTokens"


class SAMStaticPluginSpecDataKeys(SmarterEnumAbstract):
    """The keys of ``spec.data`` in a StaticPlugin manifest."""

    STATIC = "staticData"


class SAMSqlPluginSpecDataKeys(SmarterEnumAbstract):
    """The keys that hold the data of a SqlPlugin."""

    DESCRIPTION = "description"
    SQL = "sqlData"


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
