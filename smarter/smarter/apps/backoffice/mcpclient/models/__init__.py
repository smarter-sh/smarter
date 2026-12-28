"""
The Django models of the mcpclient app.

- :class:`~smarter.apps.backoffice.mcpclient.models.mcpclient.MCPClient`: a connection to a remote MCP server, as its
  manifest configures it, with the result of the last connection.
- :class:`~smarter.apps.backoffice.mcpclient.models.pin.MCPToolPin`: one definition of a tool, or of the server's
  instructions, and whether the LLM may be offered it.

Import the models, and the enumerations of their choices, from this package.
"""

from .mcpclient import MCPAuthType, MCPClient, MCPConnectionStatus, MCPTransport
from .pin import MCPToolPin, MCPToolPinKind, MCPToolPinState

__all__ = [
    "MCPClient",
    "MCPAuthType",
    "MCPConnectionStatus",
    "MCPTransport",
    "MCPToolPin",
    "MCPToolPinKind",
    "MCPToolPinState",
]
