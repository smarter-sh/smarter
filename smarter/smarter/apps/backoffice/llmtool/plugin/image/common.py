"""The logging switch, limits and error classes that the modules of the ImageSearchPlugin share."""

from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.lib.django import waffle


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PLUGIN_LOGGING)


MAX_RESPONSE_BYTES = 5_000_000


LLM_SEARCH_PARAMS = ("country", "search_lang", "safesearch", "spellcheck")
"""The search parameters, besides query and count, that the LLM may set if the plugin's llmSearchParams is true."""


class SmarterImageSearchPluginError(SmarterPluginError):
    """Base class for all ImageSearch plugin errors."""


class SmarterImageSearchRequestError(SmarterImageSearchPluginError):
    """Raised by a cached Brave Image Search API request that failed, so that failures are never cached."""
