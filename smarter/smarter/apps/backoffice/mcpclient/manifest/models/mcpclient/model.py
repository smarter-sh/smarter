"""
The manifest of an MCPClient, as a Pydantic model.

:class:`SAMMCPClient` joins the manifest's three sections, ``metadata``, ``spec`` and ``status``, each of which has a
module of its own in this package. The broker,
:class:`~smarter.apps.backoffice.mcpclient.manifest.brokers.mcpclient.SAMMCPClientBroker`, validates a manifest with it.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase

from .const import (
    MANIFEST_KIND,
)
from .metadata import SAMMCPClientMetadata
from .spec import SAMMCPClientSpec
from .status import SAMMCPClientStatus

MODULE_IDENTIFIER = MANIFEST_KIND
"""The name of the manifest in error messages: ``MCPClient``."""


class SAMMCPClient(AbstractSAMBase):
    """The manifest of an MCPClient: a connection to a remote MCP server, whose tools an LLM can call."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMMCPClientMetadata = Field(
        ...,
        description=f"The name, description, version, tags and annotations of the {MANIFEST_KIND}.",
    )
    spec: SAMMCPClientSpec = Field(
        ...,
        description=f"The settings of the {MANIFEST_KIND}.",
    )
    status: Optional[SAMMCPClientStatus] = Field(
        default=None,
        description=f"What Smarter reports about the {MANIFEST_KIND}. Read only: it is ignored when a manifest is applied.",
    )
