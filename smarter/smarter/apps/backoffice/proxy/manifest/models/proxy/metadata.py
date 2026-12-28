"""The ``metadata`` section of a Proxy manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMProxyMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Proxy.

    The proxy's URL contains its ``name``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
