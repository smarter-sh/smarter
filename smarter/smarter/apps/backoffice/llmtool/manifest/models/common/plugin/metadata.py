"""
Provides the Pydantic model of the ``metadata`` section of a plugin's manifest.

It adds ``pluginClass`` to the metadata that every kind of manifest has: which class of plugin, e.g. ``static``, the
manifest describes.
"""

from pydantic import Field, field_validator
from smarter_types import SAMPluginClasses

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase


class SAMPluginCommonMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a plugin.

    An LLMClient lists the plugin by ``name`` in its ``spec.plugins``.
    """

    pluginClass: str = Field(..., description=f"The class of the plugin. One of: {SAMPluginClasses.all()}.")

    @field_validator("pluginClass")
    def validate_plugin_class(cls, v: str) -> str:
        """
        Validate the plugin class.

        :param v: The class, e.g. ``static``.
        :returns: The class.
        :raises ValueError: If there is no such class of plugin.
        """
        if v not in SAMPluginClasses.all():
            raise ValueError(f"Invalid pluginClass '{v}'. Must be one of: {SAMPluginClasses.all()}")
        return v
