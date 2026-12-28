"""
Enumerations of the values that an MCPClient manifest accepts.

- :class:`SAMMCPClientTransport`: ``spec.config.transport``.
- :class:`SAMMCPClientAuthType`: ``spec.config.authType``.

The Django model has its own lists of choices, :class:`~smarter.apps.backoffice.mcpclient.models.MCPTransport` and
:class:`~smarter.apps.backoffice.mcpclient.models.MCPAuthType`, with the same values.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMMCPClientTransport(SmarterEnumAbstract):
    """
    The transport with which an MCPClient reaches its MCP server.

    A manifest names it in ``spec.config.transport``. The default is :attr:`HTTP`.
    """

    HTTP = "http"
    """Streamable HTTP, the MCP transport for remote servers."""

    SSE = "sse"
    """The legacy HTTP+SSE transport, which some remote servers still use."""

    STDIO = "stdio"
    """A local subprocess.

    Reserved: Smarter does not run MCP servers, so a manifest with this transport is rejected.
    """

    @classmethod
    def supported(cls) -> list[str]:
        """
        Return the transports that a manifest may name, which are all but :attr:`STDIO`.

        :returns: ``["http", "sse"]``.
        """
        return [cls.HTTP.value, cls.SSE.value]


class SAMMCPClientAuthType(SmarterEnumAbstract):
    """
    How an MCPClient authenticates with its MCP server.

    A manifest names it in ``spec.config.authType``. The default is :attr:`NONE`. Every other type needs
    ``credentials``, the name of the Smarter Secret that holds the credential.
    """

    NONE = "none"
    """No authentication."""

    API_KEY = "api_key"
    """The credential is sent in the HTTP header that ``apiKeyHeader`` names."""

    BEARER_TOKEN = "bearer_token"
    """The credential is sent as ``Authorization: Bearer <credential>``."""

    OAUTH2 = "oauth2"
    """
    An OAuth access token, sent as ``Authorization: Bearer <token>``.

    The owner authorizes the MCPClient in the console, and Smarter keeps the token in the credentials Secret and
    refreshes it (:mod:`smarter.apps.backoffice.mcpclient.oauth`). Until then, the credentials Secret's value is sent as
    it is, so a token obtained elsewhere works too.
    """
