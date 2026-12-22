"""Smarter API Manifest - Catalog.metadata."""

import os
from typing import ClassVar

from smarter.apps.frontoffice.catalog.manifest.models.catalog.const import MANIFEST_KIND
from smarter.lib.manifest.models import AbstractSAMMetadataBase

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMCatalogMetadata(AbstractSAMMetadataBase):
    """Smarter API Catalog Manifest - Metadata class."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
