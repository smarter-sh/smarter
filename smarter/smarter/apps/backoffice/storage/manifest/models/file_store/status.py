"""Smarter API Manifest - FileStore.status."""

import os
from typing import ClassVar

from smarter.apps.backoffice.storage.manifest.models.common import SAMStoredDataStatus

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMFileStoreStatus(SAMStoredDataStatus):
    """
    Smarter API FileStore Manifest - Status class.

    Read only.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
