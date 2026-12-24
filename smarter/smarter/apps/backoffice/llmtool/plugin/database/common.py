"""The logging switch, limit and error class that the modules of the SqlPlugin share."""

from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)


MAX_SQL_QUERY_LENGTH = 1000  # Maximum length of SQL query to prevent excessive load on the database


class SmarterSqlPluginError(SmarterPluginError):
    """Base class for all SQL plugin errors."""
