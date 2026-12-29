"""The ``metadata`` section of a Proxy manifest, whose ``name`` is part of the Proxy's url."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The module's name, without its extension."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMProxyMetadata(AbstractSAMMetadataBase):
    """The ``metadata`` of a Proxy.

    The proxy's URL contains its ``name``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
