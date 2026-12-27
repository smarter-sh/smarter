"""The manifest of an ApiPlugin."""

from typing import ClassVar

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)

from .const import (
    MANIFEST_KIND,
)
from .spec import SAMApiPluginSpec

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMApiPlugin(SAMPluginCommon):
    """The manifest of an ApiPlugin: a tool with which an LLM calls a web API."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMApiPluginSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
