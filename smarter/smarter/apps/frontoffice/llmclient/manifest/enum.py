"""The keys of the ``spec`` section of an LLMClient manifest."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMLLMClientSpecKeys(SmarterEnumAbstract):
    """The keys of ``spec`` in an LLMClient manifest."""

    CONFIG = "config"
    """The settings of the LLMClient: its prompt, styles and optional features."""

    PLUGINS = "plugins"
    """The names of the Plugins whose tools the LLMClient offers the LLM."""

    EXTENSIONS = "extensions"
    """The slugs of the Extensions whose tools the LLMClient offers the LLM."""

    AUTH_TOKEN = "apiKey"
    """The name of the API key that the LLMClient's clients must send."""
