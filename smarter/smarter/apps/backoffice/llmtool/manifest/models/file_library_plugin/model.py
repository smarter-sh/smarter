"""The manifest of a FileLibraryPlugin."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)

from .const import MANIFEST_KIND
from .spec import SAMFileLibraryPluginSpec
from .status import SAMFileLibraryPluginStatus

MODULE_IDENTIFIER = MANIFEST_KIND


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
