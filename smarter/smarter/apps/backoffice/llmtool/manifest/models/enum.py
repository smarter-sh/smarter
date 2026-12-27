"""
The keys that the manifests of several kinds of plugin have in common.

The keys of one kind are in the ``enum`` module of its own package.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMPluginSpecCommonData(SmarterEnumAbstract):
    """The keys that the data sections of the ApiPlugin and SqlPlugin manifests have in common."""

    PARAMETERS = "parameters"
    """The parameters that the LLM gives when it calls the tool."""
