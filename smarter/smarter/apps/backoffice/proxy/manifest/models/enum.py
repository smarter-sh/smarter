"""Enumeration classes for the manifest models."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMPluginSpecCommonData(SmarterEnumAbstract):
    """The keys that the data sections of the ApiPlugin and SqlPlugin manifests have in common."""

    PARAMETERS = "parameters"
