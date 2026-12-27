"""
The constants, the error class and the logging switch that the modules of the plugin base package share.

The package can't define them in its ``__init__``, because its modules, which ``__init__`` imports, need them.
"""

from typing import TypeVar

from smarter.apps.backoffice.llmtool.models import PluginPrompt, PluginSelector
from smarter.common.api import SmarterApiVersions
from smarter.common.exceptions import SmarterException
from smarter.lib.django import waffle

# a plugin row that is read from the database by its PluginMeta, see PluginCaching.stored_or_new_row().
PluginRowType = TypeVar("PluginRowType", PluginSelector, PluginPrompt)

SMARTER_API_MANIFEST_COMPATIBILITY = [SmarterApiVersions.V1]
"""The api versions of the manifests that a plugin can be created from."""

SMARTER_API_MANIFEST_DEFAULT_VERSION = SmarterApiVersions.V1
"""The api version of the manifest that a plugin renders."""

PLUGIN_KEY = "plugin"
"""The key of the plugin in the values of its rows, which each point to its PluginMeta."""


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PLUGIN_LOGGING)


class SmarterPluginError(SmarterException):
    """
    Raised when a plugin can't be created, read, saved or called.

    Each kind of plugin has a subclass of its own, e.g.
    :class:`~smarter.apps.backoffice.llmtool.plugin.api.common.SmarterApiPluginError`.
    """
