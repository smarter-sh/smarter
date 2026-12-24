"""The logging switch, tool parameter and error class that the modules of the SkillPlugin share."""

from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)


RESOURCE_PARAMETER = "resource"


class SmarterSkillPluginError(SmarterPluginError):
    """Base class for all Skill plugin errors."""
