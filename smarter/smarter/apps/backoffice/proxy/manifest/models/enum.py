"""
An unused copy of an enumeration of plugin manifests' keys.

The code uses :class:`smarter.apps.backoffice.llmtool.manifest.models.enum.SAMPluginSpecCommonData`.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMPluginSpecCommonData(SmarterEnumAbstract):
    """The keys that the data sections of the ApiPlugin and SqlPlugin manifests have in common."""

    PARAMETERS = "parameters"
    """The parameters of the plugin's tool."""
