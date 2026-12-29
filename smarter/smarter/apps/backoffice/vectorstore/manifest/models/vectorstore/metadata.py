"""
The Pydantic model of the ``metadata`` section of a Vectorstore manifest.

It has the resource's name, description, version, tags and annotations.
"""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMVectorstoreMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Vectorstore.

    A Vectorsearch refers to the store by its ``name``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER


__all__ = ["SAMVectorstoreMetadata"]
