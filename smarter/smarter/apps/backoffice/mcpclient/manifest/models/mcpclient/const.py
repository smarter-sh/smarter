"""
The constants of the MCPClient manifest: the defaults and limits of its ``spec.config`` fields.

The manifest's model, :mod:`~smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.spec`, enforces them, and the
Django model, :mod:`smarter.apps.backoffice.mcpclient.models.mcpclient`, has the same defaults.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.MCP_CLIENT.value
"""The manifest's ``kind``: ``MCPClient``."""

DEFAULT_TIMEOUT = 30
"""Default seconds to wait for an MCP server to connect and respond."""
MAX_TIMEOUT = 120
"""Maximum seconds to wait for an MCP server to connect and respond."""

DEFAULT_CACHE_TTL = 3600
"""Default seconds to cache an MCP server's catalog: its tools, instructions and capabilities.

One hour.
"""
MAX_CACHE_TTL = 86400
"""Maximum seconds to cache an MCP server's catalog."""

DEFAULT_PRIORITY = 100
"""Default resolution order of an MCPClient.

Lower runs first.
"""

DEFAULT_API_KEY_HEADER = "X-API-Key"
"""Default HTTP header that carries the credential of an MCPClient whose authType is api_key."""

MAX_HEADERS = 20
"""Maximum number of custom HTTP headers."""
MAX_HEADER_VALUE_LENGTH = 1024
"""Maximum length of a custom HTTP header value."""

RESERVED_HEADERS = frozenset(
    {
        "authorization",
        "connection",
        "content-length",
        "content-type",
        "cookie",
        "host",
        "keep-alive",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
        # the platform signs it, for its own MCPServer's staff-only endpoint: see smarter.apps.backoffice.mcpserver.services.acting_user.
        "x-smarter-acting-user",
        # the id of the chat's signed-in user, which the platform sends with sendUserId: see smarter.apps.backoffice.llmtool.end_user.
        "x-smarter-user-id",
    }
)
"""
The HTTP headers that a manifest may not set, in lower case.

Credentials belong in a Smarter Secret, which ``credentials`` names. The HTTP client and the MCP transport manage the
rest, as they do every header that begins with ``mcp-``, and the platform sets the two that begin with ``x-smarter-``.
"""
