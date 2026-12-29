"""The ``metadata`` section of a Database manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMDatabaseMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Database: the name and description of an application's database."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
