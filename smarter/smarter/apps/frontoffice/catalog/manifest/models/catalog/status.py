"""The read-only ``status`` section of a Catalog manifest."""

import os
from datetime import datetime
from typing import ClassVar, Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The prefix of the section's field descriptions: ``Catalog.status``."""


class SAMCatalogStatusLoad(BaseModel):
    """What the loads of a Catalog's contents from its source did.

    Read only.
    """

    model_config = ConfigDict(extra="forbid")

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".load"

    loadedAt: Optional[datetime] = Field(
        default=None,
        description="When the contents were last loaded, or empty if never. Read only.",
    )
    error: Optional[str] = Field(
        default=None,
        description=(
            "Why the last load failed, or empty if it succeeded. The Catalog keeps its "
            "last good contents. Read only."
        ),
    )
    nextLoadAt: Optional[datetime] = Field(
        default=None,
        description="When Smarter next loads the contents. Read only.",
    )
    items: int = Field(
        default=0,
        description="The number of items in the last successful load. Read only.",
    )


class SAMCatalogStatus(AbstractSAMStatusBase):
    """
    The owner of a Catalog, and the result of the last load of its contents.

    Read only. The Interviews that take their orders from the Catalog are reported in ``dependencies``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )

    load: Optional[SAMCatalogStatusLoad] = Field(
        default=None,
        description=(
            "What the loads of the contents from the Catalog's source did, or empty for a "
            f"{MANIFEST_KIND} without a source. Read only."
        ),
    )
