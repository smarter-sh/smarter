"""
The logging switch, the tool's parameter and the error class that the modules of the SkillPlugin share.

See :class:`~smarter.apps.backoffice.llmtool.plugin.skill.SkillPlugin`.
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


RESOURCE_PARAMETER = "resource"
"""The tool's one parameter: the path of the bundled file to return."""


class SmarterSkillPluginError(SmarterPluginError):
    """Raised when a SkillPlugin can't be created, read or called."""
