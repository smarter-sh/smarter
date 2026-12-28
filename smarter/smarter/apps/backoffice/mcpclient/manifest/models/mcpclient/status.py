"""
The read-only ``status`` section of an MCPClient manifest: its owner, and the result of its last connection.

The broker fills it in when it describes an MCPClient. It is ignored when a manifest is applied.
"""

import datetime
import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMStatusBase

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of the section in error messages: ``MCPClient.status``."""


class SAMMCPClientStatus(AbstractSAMStatusBase):
    """
    The owner of an MCPClient, and the result of its last connection to the MCP server.

    Read only. Besides ownership, it reports the result of the last connection to the MCP server.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    accountNumber: str = Field(
        description=f"The account number of the {MANIFEST_KIND}'s owner. Read only.",
    )

    username: str = Field(
        description=f"The username of the {MANIFEST_KIND}'s owner. Read only.",
    )

    connectionStatus: Optional[str] = Field(
        default=None,
        description=(
            "The result of the last connection to the MCP server: "
            "unconfigured, connected, disconnected or error. Read only."
        ),
    )

    protocolVersion: Optional[str] = Field(
        default=None,
        description="The MCP protocol version negotiated with the server. Read only.",
    )

    serverName: Optional[str] = Field(
        default=None,
        description="The name that the MCP server gave for itself. Read only.",
    )

    serverVersion: Optional[str] = Field(
        default=None,
        description="The version that the MCP server gave for itself. Read only.",
    )

    lastConnected: Optional[datetime.datetime] = Field(
        default=None,
        description="When Smarter last connected to the MCP server. Read only.",
    )

    lastError: Optional[str] = Field(
        default=None,
        description="The error of the last failed connection, if any. Read only.",
    )

    tools: Optional[list[str]] = Field(
        default=None,
        description=(
            f"The names of the MCP server's tools that this {MANIFEST_KIND} "
            "offers the LLM, as of the last connection. Read only."
        ),
    )
