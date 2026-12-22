"""Smarter API Catalog Manifest."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.frontoffice.catalog.manifest.models.catalog.const import MANIFEST_KIND
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.manifest.models import AbstractSAMBase

from .metadata import SAMCatalogMetadata
from .spec import SAMCatalogSpec
from .status import SAMCatalogStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMCatalog(AbstractSAMBase):
    """Smarter API Manifest - Catalog."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMCatalogMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMCatalogSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMCatalogStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
