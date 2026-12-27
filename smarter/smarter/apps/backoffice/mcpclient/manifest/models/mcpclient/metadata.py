"""The ``metadata`` section of an MCPClient manifest."""

import os
from typing import ClassVar

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase

# MCPClient
from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMMCPClientMetadata(AbstractSAMMetadataBase):
    """
    The ``metadata`` of an MCPClient.

    An LLMClient lists the MCPClient by ``name`` in its ``spec.mcpClients``.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER
