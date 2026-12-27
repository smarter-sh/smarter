"""
Provides the Pydantic model of a SqlPlugin manifest: a tool with which an LLM queries, or changes, a SQL database.

The manifest's broker, in :mod:`smarter.apps.backoffice.llmtool.manifest.brokers.sql_plugin`, validates a manifest with
it, and the kind's published JSON Schema is generated from it. Its ``spec`` is in
:mod:`smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.spec`.
"""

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
"""The name of this part of the manifest in the messages of validation errors, e.g. ``SqlPlugin``."""


class SAMSqlPlugin(SAMPluginCommon):
    """The manifest of a SqlPlugin: a tool with which an LLM queries or changes a SQL database."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMSqlPluginSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
