"""Smarter API Manifest - FileLibraryPlugin."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .spec import SAMFileLibraryPluginSpec
from .status import SAMFileLibraryPluginStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMFileLibraryPlugin(SAMPluginCommon):
    """Smarter API Manifest - FileLibraryPlugin Model."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    spec: SAMFileLibraryPluginSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMFileLibraryPluginStatus] = Field(  # type: ignore[assignment]
        default=None,
        description=(
            f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about "
            f"the {MANIFEST_KIND}, including the external id that its IAM role requires."
        ),
    )
