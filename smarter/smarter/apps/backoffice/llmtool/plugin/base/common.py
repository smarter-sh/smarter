"""What the modules of the plugin base package share: constants, the error class, and the logging condition."""

from typing import TypeVar

from smarter.apps.backoffice.llmtool.models import PluginPrompt, PluginSelector
from smarter.common.api import SmarterApiVersions
from smarter.common.exceptions import SmarterException
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches

# a plugin row that is read from the database by its PluginMeta, see PluginCaching.stored_or_new_row().
PluginRowType = TypeVar("PluginRowType", PluginSelector, PluginPrompt)

SMARTER_API_MANIFEST_COMPATIBILITY = [SmarterApiVersions.V1]
SMARTER_API_MANIFEST_DEFAULT_VERSION = SmarterApiVersions.V1
PLUGIN_KEY = "plugin"


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)


class SmarterPluginError(SmarterException):
    """Base exception for Smarter API Plugin handling."""
