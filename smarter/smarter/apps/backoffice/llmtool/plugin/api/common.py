"""The logging switch, limit and error class that the modules of the ApiPlugin share."""

from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)


MAX_API_RESULTS = 1000  # Maximum number of API response rows to return, to prevent excessive load on the remote API


class SmarterApiPluginError(SmarterPluginError):
    """Base class for all API plugin errors."""
