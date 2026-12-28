"""
The exceptions of the mcpclient app.

All of them inherit from :class:`SmarterMCPClientException`, so a caller that treats every failure alike, e.g. the
toolkit, which returns the error to the LLM as text, catches only that one:

- :class:`SmarterMCPClientConfigurationError`: the MCPClient's own settings are incomplete or wrong.
- :class:`SmarterMCPClientOAuthError`: a configuration error whose cause is the OAuth authorization.
- :class:`SmarterMCPClientConnectionError`: the MCP server could not be reached, or answered incorrectly.
- :class:`SmarterMCPClientPermissionError`: the manifest doesn't allow the tool or the resource.
- :class:`SmarterMCPClientToolError`: the tool ran, and reported an error of its own.

The REST api maps them to HTTP statuses in :func:`smarter.apps.backoffice.mcpclient.api.v1.views.views.error_status`.
"""

from smarter.apps.core.secret.oauth import SmarterOAuthError
from smarter.common.exceptions import SmarterException


class SmarterMCPClientException(SmarterException):
    """
    The base class of the mcpclient app's exceptions.

    Its ``message`` is written for the owner of the MCPClient, and is also what the LLM reads when a tool call fails.
    """

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter MCPClient error"


class SmarterMCPClientConfigurationError(SmarterMCPClientException):
    """An MCPClient is not configured correctly, e.g. its credentials Secret is missing."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter MCPClient configuration error"


class SmarterMCPClientConnectionError(SmarterMCPClientException):
    """Smarter could not connect to an MCP server, or the server did not respond correctly."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter MCPClient connection error"


class SmarterMCPClientToolError(SmarterMCPClientException):
    """An MCP server's tool reported an error, which is returned to the LLM and never cached."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter MCPClient tool error"


class SmarterMCPClientPermissionError(SmarterMCPClientException):
    """A tool or resource is not allowed by an MCPClient's allowedTools or allowedResources."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter MCPClient permission error"


class SmarterMCPClientOAuthError(SmarterMCPClientConfigurationError, SmarterOAuthError):
    """
    An oauth2 MCPClient can't be authorized, or its access token can't be refreshed (issue #1289).

    It is also a :class:`~smarter.apps.core.secret.oauth.SmarterOAuthError`, the error of the OAuth helpers that it
    shares with the FileLibraryPlugin's cloud drives.
    """

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter MCPClient OAuth error"
