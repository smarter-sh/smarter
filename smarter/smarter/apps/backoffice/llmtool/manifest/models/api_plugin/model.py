"""
Provides the Pydantic model of an ApiPlugin manifest: a tool with which an LLM calls a REST api.

The manifest's broker, in :mod:`smarter.apps.backoffice.llmtool.manifest.brokers.api_plugin`, validates a manifest with
it, and the kind's published JSON Schema is generated from it. Its ``spec`` is in
:mod:`smarter.apps.backoffice.llmtool.manifest.models.api_plugin.spec`.
"""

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
"""The name of this part of the manifest in the messages of validation errors, e.g. ``ApiPlugin``."""


class SAMApiPlugin(SAMPluginCommon):
    """The manifest of an ApiPlugin: a tool with which an LLM calls a web API."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMApiPluginSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
