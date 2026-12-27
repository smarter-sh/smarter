"""
The manifest of an ImageSearchPlugin.

.. note::

    **Experimental.** The ImageSearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental.
"""

from typing import ClassVar

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)

from .const import MANIFEST_KIND
from .spec import SAMImageSearchPluginSpec

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this part of the manifest in the messages of validation errors, e.g. ``ImageSearchPlugin``."""


class SAMImageSearchPlugin(SAMPluginCommon):
    """The manifest of an ImageSearchPlugin: a tool that searches the web for images."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMImageSearchPluginSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
