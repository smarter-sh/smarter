"""Enumerations of the keys and values in the manifests of LLMClients."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMLLMClientSpecKeys(SmarterEnumAbstract):
    """The keys of ``spec`` in an LLMClient manifest."""

    CONFIG = "config"
    PLUGINS = "plugins"
    EXTENSIONS = "extensions"
    AUTH_TOKEN = "apiKey"
