"""The ``metadata`` section of a plugin manifest."""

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
        """Validate the plugin class."""
        if v not in SAMPluginClasses.all():
            raise ValueError(f"Invalid pluginClass '{v}'. Must be one of: {SAMPluginClasses.all()}")
        return v
