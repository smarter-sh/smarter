"""The ``metadata`` section of a Catalog manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The prefix of the section's field descriptions: ``Catalog.metadata``."""


class SAMCatalogMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Catalog.

    An Interview names the catalog in its ``spec.order.catalog``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
