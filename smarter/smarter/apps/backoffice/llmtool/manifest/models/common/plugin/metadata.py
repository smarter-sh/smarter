"""Smarter API Manifest - Plugin.metadata."""

from pydantic import Field, field_validator
from smarter_types import SAMPluginClasses

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase


class SAMPluginCommonMetadata(AbstractSAMMetadataBase):
    """Smarter API Plugin Manifest - common Metadata class."""

    pluginClass: str = Field(..., description=f"The class of the plugin. one of: {SAMPluginClasses.all()}")

    @field_validator("pluginClass")
    def validate_plugin_class(cls, v: str) -> str:
        """Validate the plugin class."""
        if v not in SAMPluginClasses.all():
            raise ValueError(f"Invalid pluginClass '{v}'. Must be one of: {SAMPluginClasses.all()}")
        return v
