"""Provides :class:`PluginDataValueError`, raised for an invalid value of a plugin's data."""

# python stuff
from smarter.common.exceptions import SmarterValueError


class PluginDataValueError(SmarterValueError):
    """Custom exception for PluginData SQL errors."""
