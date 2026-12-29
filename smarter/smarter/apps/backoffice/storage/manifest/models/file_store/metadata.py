"""The ``metadata`` section of a FileStore manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMFileStoreMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a FileStore.

    A FileLibraryPlugin names the store in its ``source.fileStore``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
