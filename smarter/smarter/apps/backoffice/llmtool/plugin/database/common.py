"""
The logging switch, the limit and the error class that the modules of the SqlPlugin share.

See :class:`~smarter.apps.backoffice.llmtool.plugin.database.SqlPlugin`.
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


MAX_SQL_QUERY_LENGTH = 1000
"""
The most rows that a query returns to the LLM, whatever the plugin's ``limit``.

Despite its name, it doesn't limit the length of the query.
"""


class SmarterSqlPluginError(SmarterPluginError):
    """Raised when a SqlPlugin can't be created, read or called."""
