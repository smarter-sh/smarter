"""
The logging switch, the limit and the error class that the modules of the ApiPlugin share.

See :class:`~smarter.apps.backoffice.llmtool.plugin.api.ApiPlugin`.
"""

from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)


MAX_API_RESULTS = 1000
"""The most rows of an api's response that are returned to the LLM, whatever the plugin's ``limit``."""


class SmarterApiPluginError(SmarterPluginError):
    """Raised when an ApiPlugin can't be created, read or called."""
