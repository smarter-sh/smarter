"""Enumeration classes for the manifest models."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMPluginCommonSpecTestValues(SmarterEnumAbstract):
    """The keys of a test value in an ApiPlugin or SqlPlugin manifest."""

    NAME = "name"
    VALUE = "value"
