"""The manifest of a SqlPlugin."""

from typing import ClassVar

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)

from .const import (
    MANIFEST_KIND,
)
from .spec import SAMSqlPluginSpec

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMSqlPlugin(SAMPluginCommon):
    """The manifest of a SqlPlugin: a tool with which an LLM queries or changes a SQL database."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMSqlPluginSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
