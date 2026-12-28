"""The manifest of a Catalog."""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import MANIFEST_KIND
from .metadata import SAMCatalogMetadata
from .spec import SAMCatalogSpec
from .status import SAMCatalogStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The prefix of the manifest's field descriptions: ``Catalog``."""


class SAMCatalog(AbstractSAMBase):
    """The manifest of a Catalog: the items that a business sells, with their options and exact prices."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMCatalogMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMCatalogSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMCatalogStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
