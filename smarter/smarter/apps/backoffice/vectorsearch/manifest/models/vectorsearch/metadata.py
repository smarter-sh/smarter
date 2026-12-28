"""The ``metadata`` section of a Vectorsearch manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# Vectorsearch
from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMVectorsearchMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Vectorsearch.

    An LLMClient lists the search by ``name`` in its ``spec``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
