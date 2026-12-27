"""
The manifest of a WebsearchPlugin.

.. note::

    **Experimental.** The WebsearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from typing import ClassVar

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)

from .const import MANIFEST_KIND
from .spec import SAMWebsearchPluginSpec

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this part of the manifest in the messages of validation errors, e.g. ``WebsearchPlugin``."""


class SAMWebsearchPlugin(SAMPluginCommon):
    """The manifest of a WebsearchPlugin: a tool that searches the web and reads web pages."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMWebsearchPluginSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
