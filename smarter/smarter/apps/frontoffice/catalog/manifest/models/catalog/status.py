"""Smarter API Manifest - Catalog.status."""

import os
from datetime import datetime
from typing import ClassVar, Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.frontoffice.catalog.manifest.models.catalog.const import MANIFEST_KIND
from smarter.lib.manifest.models import AbstractSAMStatusBase

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMCatalogStatusLoad(BaseModel):
    """What the loads of a Catalog's contents from its source did.

    Read only.
    """

    model_config = ConfigDict(extra="forbid")

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".load"

    loadedAt: Optional[datetime] = Field(
        default=None,
        description=f"{class_identifier}.loadedAt: when the contents were last loaded, or empty if never. Read only.",
    )
    error: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.error: why the last load failed, or empty if it succeeded. The Catalog keeps its "
            "last good contents. Read only."
        ),
    )
    nextLoadAt: Optional[datetime] = Field(
        default=None,
        description=f"{class_identifier}.nextLoadAt: when the contents are next loaded. Read only.",
    )
    items: int = Field(
        default=0,
        description=f"{class_identifier}.items: how many items the last good load read. Read only.",
    )


class SAMCatalogStatus(AbstractSAMStatusBase):
    """
    Smarter API Catalog Manifest - Status class.

    Read only. The Interviews that take their orders from the Catalog are reported in ``dependencies``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"{class_identifier}.account_number: The account owner of this {MANIFEST_KIND}. Read only.",
    )

    username: str = Field(
        description=f"{class_identifier}.username: The Smarter user who created this {MANIFEST_KIND}. Read only.",
    )

    load: Optional[SAMCatalogStatusLoad] = Field(
        default=None,
        description=(
            f"{class_identifier}.load: what the loads of the contents from the Catalog's source did, or empty for a "
            f"{MANIFEST_KIND} without a source. Read only."
        ),
    )
