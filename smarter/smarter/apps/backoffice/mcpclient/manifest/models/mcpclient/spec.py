"""
The ``spec`` section of an MCPClient manifest.

An MCPClient connects Smarter to a remote `Model Context Protocol <https://modelcontextprotocol.io>`_
(MCP) server. When an LLMClient lists the MCPClient in its ``spec.mcpClients``, the server's
tools are offered to the LLM on each prompt, alongside the LLMClient's Plugins and Functions,
and the server's instructions are added to the system prompt.

.. code-block:: yaml

    spec:
      config:
        transport: http              # http (Streamable HTTP) or sse (legacy HTTP+SSE)
        endpointUrl: https://mcp.example.com/mcp
        headers: {}                  # optional, non-secret HTTP headers
        timeout: 30                  # seconds
        authType: bearer_token       # none, api_key, bearer_token or oauth2
        credentials: example_token   # the name of a Smarter Secret containing the credential
        oauth:                       # optional, for authType oauth2: see SAMMCPClientOAuthConfig
          scope: read write          # the scopes to request. By default, those that the server asks for
          clientId: smarter          # only for a server without Dynamic Client Registration
          clientSecret: example_cs   # the name of a Smarter Secret with clientId's client secret, if any
        apiKeyHeader: X-API-Key      # the header that carries an api_key credential
        sendUserId: false            # tell the server who the chat's signed-in user is
        allowedTools: []             # glob patterns. Empty means all of the server's tools
        allowedResources: []         # glob patterns of resource URIs the LLM may read
        includeInstructions: true    # add the server's instructions to the system prompt
        pinTools: true               # offer only approved definitions of the tools and instructions
        requireConfirmation: []      # glob patterns of the tools that run only after the user allows each call
        requireApproval: []          # glob patterns of the tools whose every call waits for an approver
        confirmDestructive: true     # also ask before each call of a tool that isn't marked read-only
        cacheTtl: 3600               # seconds to cache the server's tools and instructions
        isActive: true
        priority: 100                # lower runs first
"""

import os
import re
from typing import ClassVar, Literal, Optional
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.llmtool.plugin.safe_http import is_loopback_host
from smarter.apps.backoffice.mcpclient.manifest.enum import (
    SAMMCPClientAuthType,
    SAMMCPClientTransport,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
)
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import (
    DEFAULT_API_KEY_HEADER,
    DEFAULT_CACHE_TTL,
    DEFAULT_PRIORITY,
    DEFAULT_TIMEOUT,
    MANIFEST_KIND,
    MAX_CACHE_TTL,
    MAX_HEADER_VALUE_LENGTH,
    MAX_HEADERS,
    MAX_TIMEOUT,
    RESERVED_HEADERS,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of the section in error messages: ``MCPClient.spec``."""

HEADER_NAME_PATTERN = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}$")
"""An HTTP header name: an RFC 9110 token, of at most 64 characters."""


def validate_header_name(name: str, field: str) -> str:
    """
    Validate an HTTP header name that a manifest may set.

    :param name: The header name.
    :param field: The manifest field, for the error message.
    :returns: The header name.
    :raises SAMValidationError: If the name is not a valid header name, or is reserved.
    """
    if not HEADER_NAME_PATTERN.match(name):
        raise SAMValidationError(f"{field}: '{name}' is not a valid HTTP header name.")
    lower = name.lower()
    if lower in RESERVED_HEADERS or lower.startswith("mcp-"):
        raise SAMValidationError(
            f"{field}: the '{name}' header is reserved. Credentials belong in a Smarter Secret, via credentials."
        )
    return name


def validate_endpoint_url(url: str) -> str:
    """
    Validate an MCP server's endpoint URL.

    The URL must be https, without credentials or a fragment, and may name a port. A
    loopback host, e.g. ``http://localhost:9357/``, may also be http, because no TLS
    certificate is issued for it. Whether Smarter may connect to the URL is verified each
    time it connects: see :func:`smarter.apps.backoffice.mcpclient.connection.validate_endpoint_url`.

    :param url: The URL.
    :returns: The URL.
    :raises SAMValidationError: If the URL is not permitted.
    """
    try:
        parsed = urlparse(url)
        _ = parsed.port  # raises ValueError if the port is not a number from 0 to 65535
    except ValueError as e:
        raise SAMValidationError(f"endpointUrl: '{url}' is not a valid URL.") from e
    if not parsed.hostname:
        raise SAMValidationError(f"endpointUrl: '{url}' must be an https URL.")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and is_loopback_host(parsed.hostname)):
        raise SAMValidationError(f"endpointUrl: '{url}' must be an https URL, or an http URL of localhost.")
    if parsed.username or parsed.password:
        raise SAMValidationError("endpointUrl: must not contain credentials. Use credentials instead.")
    if parsed.fragment:
        raise SAMValidationError(f"endpointUrl: '{url}' must not contain a fragment.")
    return url


class SAMMCPClientOAuthConfig(AbstractSAMSpecBase):
    """
    The OAuth settings with which Smarter obtains access to an MCP server.

    The console's Authorize action runs the MCP authorization specification's flow: OAuth 2.1 with PKCE, the
    server's protected resource metadata (RFC 9728) and its authorization server's metadata (RFC 8414), and tokens
    bound to the server (RFC 8707). Smarter registers itself as a client (RFC 7591) unless ``clientId`` is set. See
    :mod:`smarter.apps.backoffice.mcpclient.oauth`.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".config.oauth"

    scope: Optional[str] = Field(
        default=None,
        description=("The scopes to request, separated by spaces. By default, those that the " "MCP server asks for."),
    )
    clientId: Optional[str] = Field(
        default=None,
        description=(
            "The client id that the authorization server issued to Smarter, for a "
            "server without Dynamic Client Registration. By default, Smarter registers itself."
        ),
    )
    clientSecret: Optional[str] = Field(
        default=None,
        description=("The name of the Smarter Secret that holds clientId's client " "secret, if it has one."),
    )

    @field_validator("scope", "clientId", "clientSecret")
    @classmethod
    def validate_text(cls, v: Optional[str]) -> Optional[str]:
        """
        Strip each value, and treat an empty one as unset.

        :param v: The value of ``scope``, ``clientId`` or ``clientSecret``.
        :returns: The value without surrounding whitespace, or None if nothing is left.
        """
        if v is None:
            return None
        v = v.strip()
        if not v:
            return None
        return v

    @model_validator(mode="after")
    def validate_client_secret(self) -> "SAMMCPClientOAuthConfig":
        """
        Require ``clientId`` with ``clientSecret``, because a client secret belongs to a client id.

        :returns: The model.
        :raises SAMValidationError: If only the client secret is set.
        """
        if self.clientSecret and not self.clientId:
            raise SAMValidationError("oauth.clientSecret: is the secret of oauth.clientId, which must be set too.")
        return self


class SAMMCPClientSpecConfig(AbstractSAMSpecBase):
    """The address of an MCP server, the credential for it, and which of its tools are offered to the LLM."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".config"

    # --- connection ---
    transport: Literal[tuple(SAMMCPClientTransport.supported())] = Field(  # type: ignore[valid-type]
        default=SAMMCPClientTransport.HTTP.value,
        description=(
            "The MCP transport. One of: "
            f"{SAMMCPClientTransport.supported()}. http is Streamable HTTP, and sse is the legacy "
            "HTTP+SSE transport."
        ),
    )
    endpointUrl: str = Field(
        ...,
        description="The https URL of the MCP server's endpoint.",
    )
    headers: Optional[dict[str, str]] = Field(
        default_factory=dict,
        description=(
            "Additional HTTP headers to send to the MCP server. They are not encrypted, so a credential belongs "
            "in a Secret, which credentials names."
        ),
    )
    timeout: int = Field(
        default=DEFAULT_TIMEOUT,
        ge=1,
        le=MAX_TIMEOUT,
        description="The number of seconds to wait for the MCP server to connect and respond.",
    )

    # --- auth ---
    authType: Literal[tuple(SAMMCPClientAuthType.all())] = Field(  # type: ignore[valid-type]
        default=SAMMCPClientAuthType.NONE.value,
        description=(
            "How to authenticate with the MCP server. One of: "
            f"{SAMMCPClientAuthType.all()}. oauth2 sends an OAuth access token as a bearer token: one that "
            "Smarter obtains and refreshes when the owner authorizes the MCPClient in the console, or one that "
            "the credentials Secret holds."
        ),
    )
    credentials: Optional[str] = Field(
        default=None,
        description=("The name of the Smarter Secret containing the credential. " "Required unless authType is none."),
    )
    oauth: Optional[SAMMCPClientOAuthConfig] = Field(
        default=None,
        description=(
            "For authType oauth2, how Smarter authorizes the MCPClient when its "
            "owner chooses Authorize in the console. Optional: without it, Smarter registers itself and requests "
            "the scopes that the server asks for."
        ),
    )
    apiKeyHeader: Optional[str] = Field(
        default=DEFAULT_API_KEY_HEADER,
        description="The HTTP header that carries the API key. Only with an api_key credential.",
    )

    sendUserId: bool = Field(
        default=False,
        description=(
            "Tell the MCP server who the chat's signed-in user is, with the "
            "X-Smarter-User-ID header of each tool call and resource read. The server's tools are then offered to the "
            "LLM only in authenticated sessions. Turn it on only for a server that you trust with your users' ids."
        ),
    )

    # --- capability scope ---
    allowedTools: Optional[list[str]] = Field(
        default_factory=list,
        description=(
            "Glob patterns of the tool names to offer the LLM, "
            "e.g. search_* . Empty means all of the tools that the server advertises."
        ),
    )
    allowedResources: Optional[list[str]] = Field(
        default_factory=list,
        description=(
            "Glob patterns of the resource URIs that the LLM " "may read, e.g. docs://example.com/* . Empty means none."
        ),
    )
    includeInstructions: bool = Field(
        default=True,
        description="Whether to add the MCP server's own instructions to the system prompt.",
    )
    pinTools: bool = Field(
        default=True,
        description=(
            "Offer the LLM a tool, and the server's instructions, only in a "
            "definition that was approved. The first definitions that Smarter reads are approved on sight; a tool "
            "whose description, schema or hints change later, or a new tool, waits for the owner's approval."
        ),
    )
    requireConfirmation: Optional[list[str]] = Field(
        default_factory=list,
        description=(
            "Glob patterns of the tool names that run only after the "
            "user allows each call, e.g. create_* . Smarter pauses the prompt and asks; a denied call never runs."
        ),
    )
    requireApproval: Optional[list[str]] = Field(
        default_factory=list,
        description=(
            "Glob patterns of the tool names whose every call waits for an "
            "approver of the LLMClient's account, e.g. delete_* . The prompt waits until an approver allows or denies "
            "the call in the web console, or the request expires; a denied call never runs. The LLMClient's "
            "spec.config.approval says who the approvers are."
        ),
    )
    confirmDestructive: bool = Field(
        default=True,
        description=(
            "Also ask the user before each call of a tool that the "
            "server doesn't mark read-only (readOnlyHint), or marks destructive (destructiveHint). The hints come "
            "from the server, so they can only add tools to requireConfirmation, never remove one."
        ),
    )
    cacheTtl: int = Field(
        default=DEFAULT_CACHE_TTL,
        ge=0,
        le=MAX_CACHE_TTL,
        description=(
            "Seconds to cache the MCP server's tools, instructions and "
            "capabilities, and the results of its read-only tools and resource reads. 0 disables caching."
        ),
    )

    # --- lifecycle ---
    isActive: bool = Field(
        default=True,
        description="Whether the tools of the MCP server are offered to LLMClients.",
    )
    priority: int = Field(
        default=DEFAULT_PRIORITY,
        ge=0,
        description=(
            "The position of the MCPClient in the order in which an LLMClient's MCPClients are offered to the "
            "LLM. Lower numbers come first."
        ),
    )

    @field_validator("transport", mode="before")
    @classmethod
    def validate_transport(cls, v: str) -> str:
        """
        Normalize the transport to lower case, and reject one that Smarter doesn't support.

        ``stdio`` is a valid MCP transport that Smarter reserves, so it gets an error message of its own.

        :param v: The value of ``transport``.
        :returns: The transport, in lower case.
        :raises SAMValidationError: If it isn't ``http`` or ``sse``.
        """
        v = str(v or "").strip().lower()
        if v == SAMMCPClientTransport.STDIO.value:
            raise SAMValidationError(
                "transport: stdio is not supported. Smarter connects only to remote MCP servers, via http or sse."
            )
        if v not in SAMMCPClientTransport.supported():
            raise SAMValidationError(f"transport: must be one of {SAMMCPClientTransport.supported()}, not '{v}'.")
        return v

    @field_validator("endpointUrl")
    @classmethod
    def validate_endpoint_url(cls, v: str) -> str:
        """
        Validate the endpoint's url with :func:`validate_endpoint_url`.

        :param v: The value of ``endpointUrl``.
        :returns: The url.
        :raises SAMValidationError: If the url is not permitted.
        """
        return validate_endpoint_url(v)

    @field_validator("headers")
    @classmethod
    def validate_headers(cls, v: Optional[dict[str, str]]) -> dict[str, str]:
        """
        Validate the names, the values and the number of the custom HTTP headers.

        :param v: The value of ``headers``.
        :returns: The headers, or an empty dict if there are none.
        :raises SAMValidationError: If there are more than ``MAX_HEADERS``, a name is invalid or reserved (see
            :func:`validate_header_name`), or a value is longer than ``MAX_HEADER_VALUE_LENGTH`` or has a line break.
        """
        v = v or {}
        if len(v) > MAX_HEADERS:
            raise SAMValidationError(f"headers: at most {MAX_HEADERS} headers are permitted.")
        for name, value in v.items():
            validate_header_name(name, "headers")
            if not isinstance(value, str) or len(value) > MAX_HEADER_VALUE_LENGTH or "\n" in value or "\r" in value:
                raise SAMValidationError(
                    f"headers: the value of '{name}' must be a single line of at most {MAX_HEADER_VALUE_LENGTH} characters."
                )
        return v

    @field_validator("authType", mode="before")
    @classmethod
    def validate_auth_type(cls, v: str) -> str:
        """
        Normalize the authentication type to lower case, and reject an unknown one.

        :param v: The value of ``authType``. An empty one means ``none``.
        :returns: The authentication type, in lower case.
        :raises SAMValidationError: If it isn't one of
            :class:`~smarter.apps.backoffice.mcpclient.manifest.enum.SAMMCPClientAuthType`.
        """
        v = str(v or SAMMCPClientAuthType.NONE.value).strip().lower()
        if v not in SAMMCPClientAuthType.all():
            raise SAMValidationError(f"authType: must be one of {SAMMCPClientAuthType.all()}, not '{v}'.")
        return v

    @field_validator("apiKeyHeader")
    @classmethod
    def validate_api_key_header(cls, v: Optional[str]) -> str:
        """
        Validate the name of the header that carries an API key.

        :param v: The value of ``apiKeyHeader``. An empty one means ``X-API-Key``.
        :returns: The header's name.
        :raises SAMValidationError: If the name is invalid or reserved.
        """
        return validate_header_name(v or DEFAULT_API_KEY_HEADER, "apiKeyHeader")

    @field_validator("allowedTools", "allowedResources", "requireConfirmation", "requireApproval")
    @classmethod
    def validate_patterns(cls, v: Optional[list[str]]) -> list[str]:
        """
        Strip the glob patterns, and drop the duplicates.

        :param v: The value of ``allowedTools``, ``allowedResources``, ``requireConfirmation`` or ``requireApproval``.
        :returns: The patterns, in their order.
        :raises SAMValidationError: If a pattern is empty or not a string.
        """
        patterns = []
        for pattern in v or []:
            if not isinstance(pattern, str) or not pattern.strip():
                raise SAMValidationError(
                    "allowedTools, allowedResources, requireConfirmation and requireApproval must contain "
                    "non-empty strings."
                )
            if pattern.strip() not in patterns:
                patterns.append(pattern.strip())
        return patterns

    @model_validator(mode="after")
    def validate_credentials(self) -> "SAMMCPClientSpecConfig":
        """
        Require ``credentials`` unless ``authType`` is ``none``, and allow ``oauth`` only with ``oauth2``.

        :returns: The model.
        :raises SAMValidationError: If the credentials are missing, or given for ``none``, or ``oauth`` is set for
            another ``authType``.
        """
        if self.authType == SAMMCPClientAuthType.NONE.value and self.credentials:
            raise SAMValidationError("credentials: must be empty when authType is none.")
        if self.authType != SAMMCPClientAuthType.NONE.value and not self.credentials:
            raise SAMValidationError(
                f"credentials: the name of a Smarter Secret is required when authType is {self.authType}."
            )
        if self.oauth is not None and self.authType != SAMMCPClientAuthType.OAUTH2.value:
            raise SAMValidationError("oauth: is only for authType oauth2.")
        return self


class SAMMCPClientSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` of an MCPClient manifest, whose ``config`` defines the connection."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMMCPClientSpecConfig = Field(
        ...,
        description="The address of the MCP server, the credential for it, and which of its tools are offered to the LLM.",
    )
