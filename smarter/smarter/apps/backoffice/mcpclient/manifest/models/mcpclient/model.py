"""The manifest of an MCPClient."""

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
