"""
The keys of a test value in the manifests of ApiPlugins and SqlPlugins.

A test value gives a parameter the value with which the plugin is tested.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMPluginCommonSpecTestValues(SmarterEnumAbstract):
    """The keys of a test value in an ApiPlugin or SqlPlugin manifest."""

    NAME = "name"
    """The parameter's name."""

    VALUE = "value"
    """The parameter's value."""
