"""
Provides the Pydantic model of a FileLibraryPlugin manifest: a tool that finds files, and shows them in the chat.

The manifest's broker, in :mod:`smarter.apps.backoffice.llmtool.manifest.brokers.file_library_plugin`, validates a
manifest with it, and the kind's published JSON Schema is generated from it. Its ``spec`` is in
:mod:`smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec`.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)

from .const import MANIFEST_KIND
from .spec import SAMFileLibraryPluginSpec
from .status import SAMFileLibraryPluginStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of this part of the manifest in the messages of validation errors, e.g. ``FileLibraryPlugin``."""


class SAMFileLibraryPlugin(SAMPluginCommon):
    """The manifest of a FileLibraryPlugin: a tool that finds files and shows or links them in the chat."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMFileLibraryPluginSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMFileLibraryPluginStatus] = Field(  # type: ignore[assignment]
        default=None,
        description=(
            "Read-only. Stateful status information about "
            f"the {MANIFEST_KIND}, including the external id that its IAM role requires."
        ),
    )
