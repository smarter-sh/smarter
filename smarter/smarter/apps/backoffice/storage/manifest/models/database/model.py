"""Smarter API Database Manifest."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .metadata import SAMDatabaseMetadata
from .spec import SAMDatabaseSpec
from .status import SAMDatabaseStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMDatabase(AbstractSAMBase):
    """Smarter API Manifest - Database."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMDatabaseMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMDatabaseSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMDatabaseStatus] = Field(
        default=None,
        description=(
            f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information "
            f"about the {MANIFEST_KIND}."
        ),
    )
