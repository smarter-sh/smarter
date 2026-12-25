"""Smarter API FileStore Manifest."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .metadata import SAMFileStoreMetadata
from .spec import SAMFileStoreSpec
from .status import SAMFileStoreStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMFileStore(AbstractSAMBase):
    """Smarter API Manifest - FileStore."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMFileStoreMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMFileStoreSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMFileStoreStatus] = Field(
        default=None,
        description=(
            f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information "
            f"about the {MANIFEST_KIND}."
        ),
    )
