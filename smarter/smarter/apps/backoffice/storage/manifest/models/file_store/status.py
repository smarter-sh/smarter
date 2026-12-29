"""The read-only ``status`` section of a FileStore manifest."""

import os
from typing import ClassVar

from smarter.apps.backoffice.storage.manifest.models.common import SAMStoredDataStatus

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMFileStoreStatus(SAMStoredDataStatus):
    """
    The state and size of a FileStore, and when its files will be deleted.

    Read only.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
