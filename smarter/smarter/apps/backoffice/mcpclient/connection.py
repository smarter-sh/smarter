"""
Connections to remote MCP servers.

:class:`MCPServerConnection` connects an :class:`~smarter.apps.backoffice.mcpclient.models.MCPClient` to its MCP server
with the official `MCP Python SDK <https://github.com/modelcontextprotocol/python-sdk>`_, and has three synchronous
operations, each of which opens a connection, performs the MCP handshake, and closes the connection:

- :meth:`MCPServerConnection.discover` returns the server's :class:`MCPServerCatalog`: its protocol version, identity,
  instructions, capabilities and tools.
- :meth:`MCPServerConnection.call_tool` calls one of the server's tools.
- :meth:`MCPServerConnection.read_resource` reads one of the server's resources.

The app runs them through the tool runner. See :mod:`smarter.apps.backoffice.mcpclient.execution`.

**Security.** The endpoint is user supplied, and the connection is made from the Smarter server, so every HTTP request,
including redirects and the message endpoint of the legacy SSE transport, is checked with :func:`validate_endpoint_url`:
it must be https, on the standard port, and every address its host resolves to must be public. The one exception is the
local environment, where a loopback host, e.g. ``http://localhost:9357``, is permitted, so that a developer's MCPClients
can reach the platform's own MCP server.

Credentials are read from the MCPClient's Smarter Secret when a connection is made, and are sent only as HTTP headers.
The stdio transport, which would run a command on the Smarter server, is not supported.
"""

import asyncio
import fnmatch
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Awaitable, Callable, Optional, TypeVar, Union

import anyio
import anyio.to_thread
import httpx2
import mcp_types
from mcp import Client
from mcp.client import Transport
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.backoffice.llmtool.end_user import (
    END_USER_ID_HEADER,
    EndUser,
    header_value,
)
from smarter.apps.backoffice.llmtool.plugin.safe_http import validate_destination_url
from smarter.apps.backoffice.mcpserver.services import (
    ACTING_USER_HEADER,
    acting_user_headers,
    current_acting_user,
)
from smarter.common.const import VERSION
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import mask_url_paths
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .exceptions import (
    SmarterMCPClientConfigurationError,
    SmarterMCPClientConnectionError,
    SmarterMCPClientPermissionError,
)
from .models import MCPAuthType, MCPClient, MCPTransport

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])

T = TypeVar("T")
"""The type of an operation's result."""

CLIENT_NAME = "smarter"
"""The client name that Smarter gives in the MCP handshake."""

CLIENT_VERSION = str(VERSION.get("__version__", "0.0.0"))
"""The client version that Smarter gives in the MCP handshake: the platform's version."""

USER_AGENT = f"Smarter/{CLIENT_VERSION} MCPClient (+https://smarter.sh)"
"""The ``User-Agent`` header of every request to an MCP server."""

MAX_TOOL_PAGES = 10
"""The maximum number of tools/list pages to fetch."""
MAX_TOOLS = 500
"""The maximum number of tools to accept from a server."""
MAX_RESULT_CHARACTERS = 20000
"""The maximum length of a tool result or resource returned to the LLM."""
MAX_INSTRUCTIONS_CHARACTERS = 4000
"""The maximum length of a server's instructions added to the system prompt."""
TRUNCATION_MARKER = "\n\n[content truncated]"
"""The end of a text that :func:`truncate` shortened."""


def truncate(text: str, max_characters: int) -> str:
    """
    Truncate text to at most ``max_characters``, marking the truncation.

    :param text: The text.
    :param max_characters: The maximum length.
    :returns: The text, truncated if necessary.
    """
    if len(text) <= max_characters:
        return text
    return text[: max_characters - len(TRUNCATION_MARKER)] + TRUNCATION_MARKER


def matches_any(value: str, patterns: Optional[list[str]]) -> bool:
    """
    Return whether a value matches any of a list of glob patterns.

    :param value: The value, e.g. a tool name or a resource URI.
    :param patterns: Glob patterns, e.g. ``search_*``.
    :returns: True if the value matches a pattern.
    """
    return any(fnmatch.fnmatchcase(value, pattern) for pattern in patterns or [])


class MCPEndpoint(BaseModel):
    """
    What it takes to connect to an MCPClient's MCP server, resolved from the MCPClient.

    Plain values, with no database access: the credential is already decrypted, into ``headers``,
    and the acting user, if any, already signed. :meth:`MCPServerConnection.endpoint` resolves it
    in the app, and an :class:`MCPServerConnection` built from it connects without the MCPClient,
    as a worker without database access must (ADR-038).

    .. warning::

        ``headers`` holds the credential. It is excluded from ``repr()``. Never log the model's
        ``model_dump()``.

    :ivar name: The MCPClient's name, for messages.
    :ivar endpoint_url: The MCP server's URL. It is checked again before each request.
    :ivar transport: ``http`` (Streamable HTTP) or ``sse``.
    :ivar timeout: Seconds to wait for the server to connect and respond.
    :ivar headers: The request headers: the MCPClient's custom headers, its credential, and the
        signed acting user for this platform's staff-only MCP server.
    :ivar allowed_tools: The MCPClient's ``allowed_tools`` patterns, checked again before a call.
    :ivar allowed_resources: The MCPClient's ``allowed_resources`` patterns.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    endpoint_url: str
    transport: str = str(MCPTransport.HTTP)
    timeout: float = 30.0
    headers: dict[str, str] = Field(default_factory=dict, repr=False)
    allowed_tools: list[str] = Field(default_factory=list)
    allowed_resources: list[str] = Field(default_factory=list)


MCPPermissions = Union[MCPClient, MCPEndpoint]
"""Whatever carries ``allowed_tools`` and ``allowed_resources``: an MCPClient, or its resolved endpoint."""


def is_tool_allowed(mcpclient: MCPPermissions, tool_name: str) -> bool:
    """
    Return whether an MCPClient offers one of its server's tools to the LLM.

    :param mcpclient: The MCPClient, or its resolved endpoint.
    :param tool_name: The name of the tool, as the server reports it.
    :returns: True if ``allowed_tools`` is empty, or the name matches one of its patterns.
    """
    return not mcpclient.allowed_tools or matches_any(tool_name, mcpclient.allowed_tools)


def is_resource_allowed(mcpclient: MCPPermissions, uri: str) -> bool:
    """
    Return whether the LLM may read one of an MCPClient's server's resources.

    :param mcpclient: The MCPClient, or its resolved endpoint.
    :param uri: The URI of the resource.
    :returns: True if the URI matches one of the ``allowed_resources`` patterns. If there
        are none, no resource may be read.
    """
    return matches_any(uri, mcpclient.allowed_resources)


def run_sync(fn: Callable[[], Awaitable[T]]) -> T:
    """
    Run a coroutine function to completion, from synchronous code.

    The prompt pipeline, the Celery tasks and the views are synchronous. If this thread
    already runs an event loop, the coroutine is run in a new event loop in another thread.

    :param fn: A function that returns the coroutine to run.
    :returns: The coroutine's result.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(fn())  # type: ignore[arg-type]
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(lambda: asyncio.run(fn())).result()  # type: ignore[arg-type]


def leaf_exception(e: BaseException) -> BaseException:
    """
    Return the first leaf of an exception group, which may be nested, or the exception itself.

    The async libraries raise an :class:`ExceptionGroup`, whose own message doesn't say what failed.

    :param e: The exception.
    :returns: The innermost exception.
    """
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return e


def validate_endpoint_url(url: str) -> None:
    """
    Validate that Smarter may connect to an MCP server's URL.

    In the local environment, a loopback host, e.g. ``http://localhost:9357/`` or
    ``https://127.0.0.1/``, is permitted, on any port, so that a developer's MCPClients can
    reach MCP servers that run on their machine, such as the platform's own. Every other
    URL, and every URL in every other environment, must be https on the standard port, to a
    host with public addresses only. See
    :func:`~smarter.apps.backoffice.llmtool.plugin.safe_http.validate_destination_url`, which this calls.

    :param url: The URL.
    :raises SafeHttpError: If the URL is not permitted.
    """
    validate_destination_url(url)


async def guard_request(request: httpx2.Request) -> None:
    """
    Refuse a request whose url :func:`validate_endpoint_url` does not permit, as an httpx2 request hook.

    :param request: The request about to be sent.
    :raises SafeHttpError: If the URL is not https, not on the standard port, or its host resolves to an address that is
        not public.
    """
    await anyio.to_thread.run_sync(validate_endpoint_url, str(request.url))


def guarded_http_client(
    headers: Optional[dict[str, str]] = None,
    timeout: Optional[httpx2.Timeout] = None,
    auth: Optional[httpx2.Auth] = None,
) -> httpx2.AsyncClient:
    """
    Create an httpx2 client whose every request is checked by :func:`guard_request`.

    It doesn't follow redirects by itself. Its signature matches the MCP SDK's ``McpHttpClientFactory``, so that it can
    also be passed to :func:`mcp.client.sse.sse_client`.

    :param headers: The headers of every request.
    :param timeout: The timeouts.
    :param auth: The authentication, which the SDK's factory signature has. Smarter sends its credential in ``headers``.
    :returns: The client, an async context manager.
    """
    return httpx2.AsyncClient(
        headers=headers,
        timeout=timeout,
        auth=auth,
        follow_redirects=False,
        event_hooks={"request": [guard_request]},
    )


@dataclass(frozen=True)
class MCPToolInfo:
    """
    A tool that an MCP server advertises, as its catalog describes it.

    :ivar name: The tool's name, by which it is called.
    :ivar description: What the tool does, for the LLM.
    :ivar title: The tool's name for people, if the server gives one.
    :ivar input_schema: The JSON Schema of its arguments.
    :ivar read_only: The server's ``readOnlyHint``, or None if it gives none.
    :ivar destructive: The server's ``destructiveHint``, or None if it gives none.
    """

    name: str
    description: str = ""
    title: Optional[str] = None
    input_schema: SmarterDictType = field(default_factory=dict)
    read_only: Optional[bool] = None
    destructive: Optional[bool] = None


@dataclass(frozen=True)
class MCPServerCatalog:
    """
    What an MCP server reported about itself in the handshake, and its list of tools.

    :ivar protocol_version: The MCP protocol version that was negotiated.
    :ivar server_name: The name that the server gives for itself.
    :ivar server_version: The version that the server gives for itself.
    :ivar instructions: The server's instructions for the LLM, if any.
    :ivar has_tools: Whether the server has tools.
    :ivar has_resources: Whether the server has resources.
    :ivar tools: Its tools, at most ``MAX_TOOLS``, whether or not the MCPClient allows them.
    """

    protocol_version: Optional[str] = None
    server_name: Optional[str] = None
    server_version: Optional[str] = None
    instructions: Optional[str] = None
    has_tools: bool = False
    has_resources: bool = False
    tools: list[MCPToolInfo] = field(default_factory=list)

    def to_dict(self) -> SmarterDictType:
        """
        Return the catalog as a JSON-serializable dict, for the cache and for the tool runner's result.

        :returns: The fields, with each tool as a dict.
        """
        return asdict(self)

    @classmethod
    def from_dict(cls, data: SmarterDictType) -> "MCPServerCatalog":
        """
        Return the catalog of a dict that :meth:`to_dict` returned.

        :param data: The dict, which is not changed.
        :returns: The catalog.
        """
        data = dict(data)
        data["tools"] = [MCPToolInfo(**tool) for tool in data.get("tools", [])]
        return cls(**data)


@dataclass(frozen=True)
class MCPToolResult:
    """
    The result of a tool call, as text for the LLM.

    :ivar text: The result's text, or the description of the error.
    :ivar is_error: Whether the tool reported an error.
    """

    text: str
    is_error: bool = False


def content_to_text(block: mcp_types.ContentBlock) -> str:
    """
    Render one content block of a tool result as text for the LLM.

    Text is returned as is. Binary content, like images and audio, is described rather
    than included, because the chat completion's tool message can only carry text.

    :param block: An MCP content block.
    :returns: The block, as text.
    """
    if isinstance(block, mcp_types.TextContent):
        return block.text
    if isinstance(block, (mcp_types.ImageContent, mcp_types.AudioContent)):
        return f"[{block.type} content ({block.mime_type}) omitted]"
    if isinstance(block, mcp_types.EmbeddedResource):
        resource = block.resource
        if isinstance(resource, mcp_types.TextResourceContents):
            return resource.text
        return f"[binary resource {resource.uri} ({resource.mime_type}) omitted]"
    if isinstance(block, mcp_types.ResourceLink):
        return f"[resource: {block.name} {block.uri}]"
    return f"[{getattr(block, 'type', type(block).__name__)} content omitted]"


class MCPServerConnection:
    """
    A connection to an MCPClient's MCP server.

    It is built from the MCPClient, in the app, or from its resolved :class:`MCPEndpoint`, where
    there is no database (ADR-038). :meth:`endpoint` resolves the one from the other.

    :param mcpclient: The MCPClient.
    :param endpoint: Its resolved endpoint, instead of the MCPClient.
    :param end_user: The chat's signed-in user, for a tool call or a resource read. The server learns the user's id if
        the MCPClient has ``sendUserId``. Leave it out for the catalog, which every user shares.
    :raises SmarterMCPClientConfigurationError: If neither an MCPClient nor an endpoint is given.
    """

    def __init__(
        self,
        mcpclient: Optional[MCPClient] = None,
        *,
        endpoint: Optional[MCPEndpoint] = None,
        end_user: Optional[EndUser] = None,
    ):
        if mcpclient is None and endpoint is None:
            raise SmarterMCPClientConfigurationError("An MCPServerConnection needs an MCPClient or an MCPEndpoint.")
        self.mcpclient = mcpclient
        self.resolved_endpoint = endpoint
        self.end_user = end_user
        # kept now, in the caller's thread: the async calls may run in a thread of their own, which
        # a context variable doesn't follow.
        self.acting_user = current_acting_user()

    def __repr__(self) -> str:
        """Return the class's name and the MCPClient's, never the endpoint, whose headers hold the credential."""
        return f"<{self.__class__.__name__} mcpclient={self.name}>"

    @property
    def name(self) -> str:
        """Return the MCPClient's name, for messages."""
        if self.resolved_endpoint is not None:
            return self.resolved_endpoint.name
        return self.require_mcpclient().name

    @property
    def permissions(self) -> MCPPermissions:
        """
        Return what carries ``allowed_tools`` and ``allowed_resources``.

        :returns: The MCPClient, or, without it, the resolved endpoint.
        """
        if self.mcpclient is not None:
            return self.mcpclient
        return self.endpoint()

    def require_mcpclient(self) -> MCPClient:
        """
        Return the MCPClient, which only a connection that was built from one has.

        :returns: The MCPClient.
        :raises SmarterMCPClientConfigurationError: If this connection was built from an endpoint only.
        """
        if self.mcpclient is None:
            raise SmarterMCPClientConfigurationError(
                f"{self.name}: this connection was built from a resolved endpoint, without its MCPClient."
            )
        return self.mcpclient

    @property
    def timeout(self) -> float:
        """Return the seconds to wait for the MCP server to connect and respond."""
        if self.resolved_endpoint is not None:
            return self.resolved_endpoint.timeout
        return float(self.require_mcpclient().timeout or 30)

    def endpoint(self) -> MCPEndpoint:
        """
        Return the resolved endpoint: everything needed to connect, without the database.

        Resolving it reads the credential from the MCPClient's Smarter Secret, and signs the acting
        user, so it is resolved once, when it is first needed, and only in the app. The URL isn't
        checked here: :meth:`run` checks it before every connection.

        :returns: The endpoint.
        :raises SmarterMCPClientConfigurationError: If the MCPClient has no endpoint URL, or its
            credential is missing.
        """
        if self.resolved_endpoint is not None:
            return self.resolved_endpoint
        mcpclient = self.require_mcpclient()
        if not mcpclient.endpoint_url:
            raise SmarterMCPClientConfigurationError(f"MCPClient {mcpclient.name} has no endpointUrl.")
        headers = self.request_headers()
        transport = mcpclient.transport or MCPTransport.HTTP
        self.resolved_endpoint = MCPEndpoint(
            name=mcpclient.name,
            endpoint_url=mcpclient.endpoint_url,
            transport=str(transport),
            timeout=self.timeout,
            headers=headers,
            allowed_tools=list(mcpclient.allowed_tools or []),
            allowed_resources=list(mcpclient.allowed_resources or []),
        )
        return self.resolved_endpoint

    def credential(self) -> str:
        """
        Return the MCPClient's credential, from its Smarter Secret.

        An oauth2 MCPClient that Smarter authorized gets its access token from
        :func:`~smarter.apps.backoffice.mcpclient.oauth.current_access_token`, which refreshes it first when it is about
        to expire. Any other MCPClient sends its Secret as it is.

        :returns: The decrypted credential: never log it.
        :raises SmarterMCPClientConfigurationError: If the Secret is missing or empty, or an expired access token can't
            be refreshed.
        """
        # pylint: disable=C0415
        from .oauth import current_access_token

        mcpclient = self.require_mcpclient()
        access_token = current_access_token(mcpclient)
        if access_token:
            return access_token
        secret = mcpclient.credentials
        value = secret.get_secret() if secret else None
        if not value:
            raise SmarterMCPClientConfigurationError(
                f"MCPClient {mcpclient.name} requires a credentials Secret for authType {mcpclient.auth_type}."
            )
        return value

    def request_headers(self) -> dict[str, str]:
        """
        Return the HTTP headers to send to the MCP server: its custom headers, and its credential.

        A request to one of this platform's own MCPServer endpoints also carries the signed acting user, the user who is
        chatting, from :func:`~smarter.apps.backoffice.mcpserver.services.acting_user.acting_user_headers`. No other
        server gets it.

        With ``sendUserId``, a tool call carries the id of the chat's signed-in user. See
        :mod:`smarter.apps.backoffice.llmtool.end_user`.

        :returns: The headers, by name: never log them.
        :raises SmarterMCPClientConfigurationError: If the credential is missing.
        """
        mcpclient = self.require_mcpclient()
        headers: dict[str, str] = {}
        for name, value in (mcpclient.headers or {}).items():
            # only the platform says who the user is, whatever the case of a stored header's name.
            if str(name).lower() in (ACTING_USER_HEADER.lower(), END_USER_ID_HEADER.lower()):
                continue
            headers[str(name)] = str(value)
        headers["User-Agent"] = USER_AGENT
        auth_type = mcpclient.auth_type or MCPAuthType.NONE
        if auth_type == MCPAuthType.API_KEY:
            headers[mcpclient.api_key_header or "X-API-Key"] = self.credential()
        elif auth_type in (MCPAuthType.BEARER_TOKEN, MCPAuthType.OAUTH2):
            headers["Authorization"] = f"Bearer {self.credential()}"
        signed = acting_user_headers(mcpclient.endpoint_url, self.acting_user)
        headers.update(signed)
        if mcpclient.send_user_id and self.end_user is not None:
            headers[END_USER_ID_HEADER] = header_value(self.end_user.user_id)
        return headers

    def server_target(self, http_client: httpx2.AsyncClient) -> Transport:
        """
        Return what the MCP SDK's :class:`mcp.Client` connects to: the MCPClient's transport.

        Both transports are async context managers that yield the SDK's ``TransportStreams``, a (read stream, write
        stream) pair, which is the SDK's :class:`mcp.client.Transport` protocol.

        :param http_client: The guarded httpx2 client, for the Streamable HTTP transport.
        :returns: A :func:`~mcp.client.streamable_http.streamable_http_client` or :func:`~mcp.client.sse.sse_client`
            context manager.
        :raises SmarterMCPClientConfigurationError: If the transport is not supported.
        """
        endpoint = self.endpoint()
        url = endpoint.endpoint_url
        transport = endpoint.transport
        if transport == MCPTransport.HTTP:
            return streamable_http_client(url, http_client=http_client)
        if transport == MCPTransport.SSE:
            return sse_client(
                url,
                headers=dict(http_client.headers),
                timeout=self.timeout,
                sse_read_timeout=self.timeout,
                httpx_client_factory=guarded_http_client,
            )
        raise SmarterMCPClientConfigurationError(f"MCPClient {endpoint.name}: transport {transport} is not supported.")

    def run(self, operation: Callable[[Client], Awaitable[T]], description: str) -> T:
        """
        Connect to the MCP server, perform the handshake, run an operation, and disconnect.

        :param operation: An async function of the connected :class:`mcp.Client`.
        :param description: What the operation does, for error messages.
        :returns: The operation's result.
        :raises SmarterMCPClientConnectionError: If the server cannot be reached, fails the
            handshake, returns an error, or does not respond within the timeout.
        :raises SmarterMCPClientConfigurationError: If the MCPClient is misconfigured.
        """
        endpoint = self.endpoint()
        try:
            validate_endpoint_url(endpoint.endpoint_url)
        except SmarterValueError as e:
            # the endpoint's path or query can hold a credential, and the message is logged and shown in the chat.
            message = mask_url_paths(e.message)
            raise SmarterMCPClientConnectionError(f"MCPClient {endpoint.name}: {message}") from e
        headers = endpoint.headers

        async def connect_and_run() -> T:
            """
            Connect, run the operation, and disconnect, within the connection's timeout.

            :returns: The operation's result.
            """
            timeout = httpx2.Timeout(self.timeout, read=self.timeout)
            with anyio.fail_after(self.timeout):
                async with guarded_http_client(headers=headers, timeout=timeout) as http_client:
                    client = Client(
                        self.server_target(http_client),
                        mode="legacy",
                        read_timeout_seconds=self.timeout,
                        client_info=mcp_types.Implementation(name=CLIENT_NAME, version=CLIENT_VERSION),
                    )
                    async with client:
                        return await operation(client)

        try:
            return run_sync(connect_and_run)
        except (SmarterMCPClientConfigurationError, SmarterMCPClientPermissionError):
            raise
        except BaseException as e:  # pylint: disable=broad-exception-caught
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            cause = leaf_exception(e)
            message = self._failure_message(cause)
            # the message can quote what the user asked for: the receivers log it, without a resource's URI.
            logger.warning("%s: could not %s: %s", endpoint.name, description, type(cause).__name__)
            raise SmarterMCPClientConnectionError(
                f"MCPClient {endpoint.name} could not {description}: {message}"
            ) from cause

    def _failure_message(self, cause: BaseException) -> str:
        """
        Describe why :py:meth:`run` failed, for its error message, which is logged and shown in the chat.

        A url is shortened to its host, because its path or query can hold a credential.

        :param cause: The innermost exception that the operation raised. See :func:`leaf_exception`.
        :returns: The timeout, the HTTP status and host of an HTTP error, or the exception's own message.
        """
        if isinstance(cause, TimeoutError):
            message = f"timed out after {self.timeout:g} seconds"
        elif isinstance(cause, SmarterValueError):
            message = cause.message
        elif isinstance(cause, httpx2.HTTPStatusError):
            message = f"HTTP {cause.response.status_code} from {cause.request.url}"
        else:
            message = str(cause) or type(cause).__name__
        return mask_url_paths(message)

    def require_allowed_tool(self, tool_name: str) -> None:
        """
        Refuse a tool that ``allowed_tools`` doesn't allow.

        :param tool_name: The name of the tool, as the server reports it.
        :raises SmarterMCPClientPermissionError: If the tool isn't allowed.
        """
        if not is_tool_allowed(self.permissions, tool_name):
            raise SmarterMCPClientPermissionError(f"MCPClient {self.name} does not allow the tool {tool_name}.")

    def require_allowed_resource(self, uri: str) -> None:
        """
        Refuse a resource that ``allowed_resources`` doesn't allow.

        :param uri: The URI of the resource.
        :raises SmarterMCPClientPermissionError: If the resource isn't allowed.
        """
        if not is_resource_allowed(self.permissions, uri):
            raise SmarterMCPClientPermissionError(f"MCPClient {self.name} does not allow reading the resource {uri}.")

    # -------------------------------------------------------------------------
    # operations
    # -------------------------------------------------------------------------
    def discover(self) -> MCPServerCatalog:
        """
        Return the MCP server's catalog: its identity, instructions, capabilities and tools.

        At most ``MAX_TOOL_PAGES`` pages of tools are read, and at most ``MAX_TOOLS`` tools are returned.

        :returns: The catalog, with the server's tools whether or not ``allowed_tools`` allows them.
        :raises SmarterMCPClientConnectionError: If the server cannot be reached, or answers incorrectly.
        :raises SmarterMCPClientConfigurationError: If the MCPClient is misconfigured.
        """

        async def operation(client: Client) -> MCPServerCatalog:
            """
            List the server's tools, page by page, if it has the capability.

            :param client: The connected client.
            :returns: The server's catalog.
            """
            capabilities = client.server_capabilities
            tools: list[MCPToolInfo] = []
            if capabilities.tools is not None:
                cursor = None
                for _ in range(MAX_TOOL_PAGES):
                    result = await client.list_tools(cursor=cursor)
                    for tool in result.tools:
                        annotations = tool.annotations
                        tools.append(
                            MCPToolInfo(
                                name=tool.name,
                                description=tool.description or "",
                                title=tool.title,
                                input_schema=dict(tool.input_schema or {}),
                                read_only=annotations.read_only_hint if annotations else None,
                                destructive=annotations.destructive_hint if annotations else None,
                            )
                        )
                    cursor = result.next_cursor
                    if not cursor or len(tools) >= MAX_TOOLS:
                        break
            server_info = client.server_info
            return MCPServerCatalog(
                protocol_version=client.protocol_version,
                server_name=server_info.name if server_info else None,
                server_version=server_info.version if server_info else None,
                instructions=client.instructions,
                has_tools=capabilities.tools is not None,
                has_resources=capabilities.resources is not None,
                tools=tools[:MAX_TOOLS],
            )

        return self.run(operation, "list its tools")

    def call_tool(self, tool_name: str, arguments: Optional[SmarterDictType] = None) -> MCPToolResult:
        """
        Call one of the MCP server's tools.

        :param tool_name: The name of the tool, as the server reports it.
        :param arguments: The tool's arguments.
        :returns: The result, as text for the LLM. If the tool reports an error, the result's
            ``is_error`` is True, and its text describes the error.
        :raises SmarterMCPClientPermissionError: If ``allowed_tools`` does not allow the tool.
        """
        self.require_allowed_tool(tool_name)

        async def operation(client: Client) -> MCPToolResult:
            """
            Call the tool, and convert its result to text, truncated to :data:`MAX_RESULT_CHARACTERS`.

            :param client: The connected client.
            :returns: The result.
            """
            result = await client.call_tool(tool_name, arguments or {})
            parts = [content_to_text(block) for block in result.content or []]
            if result.structured_content and not any(
                isinstance(block, mcp_types.TextContent) for block in result.content or []
            ):
                parts.append(json.dumps(result.structured_content))
            text = truncate("\n\n".join(part for part in parts if part), MAX_RESULT_CHARACTERS)
            return MCPToolResult(text=text, is_error=bool(result.is_error))

        return self.run(operation, f"call the tool {tool_name}")

    def read_resource(self, uri: str) -> str:
        """
        Read one of the MCP server's resources.

        :param uri: The URI of the resource.
        :returns: The resource's text content, for the LLM.
        :raises SmarterMCPClientPermissionError: If ``allowed_resources`` does not allow the URI.
        """
        self.require_allowed_resource(uri)

        async def operation(client: Client) -> str:
            """
            Read the resource, and join its text contents, truncated to :data:`MAX_RESULT_CHARACTERS`.

            :param client: The connected client.
            :returns: The text, in which a note replaces each binary content.
            """
            result = await client.read_resource(uri)
            parts = []
            for contents in result.contents or []:
                if isinstance(contents, mcp_types.TextResourceContents):
                    parts.append(contents.text)
                else:
                    parts.append(f"[binary resource {contents.uri} ({contents.mime_type}) omitted]")
            return truncate("\n\n".join(parts), MAX_RESULT_CHARACTERS)

        return self.run(operation, "read the resource")


__all__ = [
    "MCPEndpoint",
    "MCPPermissions",
    "MCPServerCatalog",
    "MCPServerConnection",
    "MCPToolInfo",
    "MCPToolResult",
    "is_resource_allowed",
    "is_tool_allowed",
    "matches_any",
    "run_sync",
    "truncate",
    "validate_endpoint_url",
]
