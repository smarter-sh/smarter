"""
Smarter API Plugin Manifest - enumerated datatypes.

The classes of plugin, the values of a manifest's ``metadata.pluginClass``, are smarter-types'
:class:`smarter_types.SAMPluginClasses`.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


###############################################################################
# Enums for describing possible manifest key values
###############################################################################
class SAMPluginCommonSpecSelectorKeyDirectiveValues(SmarterEnumAbstract):
    """Smarter API Plugin Spec Selector keys enumeration."""

    # Smarter handler applied key word search
    SEARCHTERMS = "search_terms"

    # Plugin is always selected, for every prompt request
    ALWAYS = "always"

    # Plugin is included in a list of plugins shown to an LLM prompt
    # in which we ask it to select suitable plugins to use for the prompt
    LLM = "llm"


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMPluginCommonMetadataKeys(SmarterEnumAbstract):
    """Smarter API Plugin Metadata keys enumeration."""

    PLUGIN_CLASS = "pluginClass"


class SAMPluginSpecKeys(SmarterEnumAbstract):
    """
    Smarter API Plugin Spec keys enumeration.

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
    """Smarter API Plugin Spec Selector keys enumeration."""

    DIRECTIVE = "directive"
    SEARCHTERMS = "searchTerms"


class SAMPluginCommonSpecPromptKeys(SmarterEnumAbstract):
    """Smarter API Plugin Spec Prompt keys enumeration."""

    PROVIDER = "provider"
    SYSTEMROLE = "systemRole"
    MODEL = "model"
    TEMPERATURE = "temperature"
    MAXTOKENS = "maxTokens"


class SAMStaticPluginSpecDataKeys(SmarterEnumAbstract):
    """Smarter API Plugin Spec Data keys enumeration."""

    STATIC = "staticData"


class SAMSqlPluginSpecDataKeys(SmarterEnumAbstract):
    """Smarter API Plugin Spec Data keys enumeration."""

    DESCRIPTION = "description"
    SQL = "sqlData"


###############################################################################
# ApiConnection Spec keys
###############################################################################
class SAMApiConnectionSpecKeys(SmarterEnumAbstract):
    """Smarter API Plugin Spec Data keys enumeration."""

    CONNECTION = "connection"


class SAMApiConnectionSpecConnectionKeys(SmarterEnumAbstract):
    """Smarter API Plugin Spec Data keys enumeration."""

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
    """Smarter API Plugin Spec Data keys enumeration."""

    CONNECTION_STRING = "connection_string"
    IS_VALID = "is_valid"


###############################################################################
# SqlConnection Spec keys
###############################################################################
class SAMSqlConnectionSpecKeys(SmarterEnumAbstract):
    """Smarter API Plugin Spec Data keys enumeration."""

    CONNECTION = "connection"


class SAMSqlConnectionSpecConnectionKeys(SmarterEnumAbstract):
    """Smarter API Plugin Spec Data keys enumeration."""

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
    """Smarter API Plugin Spec Data keys enumeration."""

    CONNECTION_STRING = "connection_string"
    IS_VALID = "is_valid"
