"""
The logging switch, the limit and the error classes that the modules of the ImageSearchPlugin share.

See :class:`~smarter.apps.backoffice.llmtool.plugin.image.ImageSearchPlugin`.
"""

from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.lib.django import waffle


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PLUGIN_LOGGING)


MAX_RESPONSE_BYTES = 5_000_000
"""The largest response of the Brave Image Search API that is read."""


LLM_SEARCH_PARAMS = ("country", "search_lang", "safesearch", "spellcheck")
"""The search parameters, besides query and count, that the LLM may set if the plugin's llmSearchParams is true."""


class SmarterImageSearchPluginError(SmarterPluginError):
    """Raised when an ImageSearchPlugin can't be created, read or called."""


class SmarterImageSearchRequestError(SmarterImageSearchPluginError):
    """Raised by a cached Brave Image Search API request that failed, so that failures are never cached."""
