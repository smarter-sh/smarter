"""
Pydantic models of the MCPClients' REST api responses (``/api/v1/mcpclients/``).

The REST api's views build their responses from these models, and the Smarter api's OpenAPI
document (:mod:`smarter.apps.backoffice.api.v1.contract.openapi`) publishes their JSON Schemas.

:class:`MCPClientApiMCPClient` is an MCPClient, as :class:`smarter.apps.backoffice.mcpclient.serializers.MCPClientSerializer`
returned it before the api was modeled, which clients already read. One value changed: its
``canDelete`` is computed for the requesting user. The other models replace the dicts that the
views built by hand, with the same keys. ``lastConnected`` is now an ISO 8601 date-time ending in
``Z``, where it ended in ``+00:00``: the same instant.

The models forbid extra fields: the api returns exactly what they declare.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Literal, Optional

from pydantic import Field, JsonValue

from smarter.apps.core.account.contract.models import (
    AccountApiModel,
    AccountApiUserProfile,
    MetaDataApiAnnotations,
)
from smarter.apps.core.account.serializers import user_can_delete
from smarter.lib.manifest.enum import SAMSharing

if TYPE_CHECKING:
    from smarter.apps.backoffice.mcpclient.connection import (
        MCPServerCatalog,
        MCPToolInfo,
        MCPToolResult,
    )
    from smarter.apps.backoffice.mcpclient.models import MCPClient, MCPToolPin


MCPClientApiTransport = Literal["stdio", "sse", "http"]
"""The choices of ``MCPClient.transport``.

A test fails if the two differ.
"""

MCPClientApiAuthType = Literal["none", "api_key", "oauth2", "bearer_token"]
"""The choices of ``MCPClient.auth_type``.

A test fails if the two differ.
"""

MCPClientApiConnectionStatus = Literal["unconfigured", "connected", "disconnected", "error"]
"""The choices of ``MCPClient.status``: the result of the last connection.

A test fails if the two differ.
"""

MCPClientApiPinKind = Literal["tool", "instructions"]
"""The choices of ``MCPToolPin.kind``.

A test fails if the two differ.
"""

MCPClientApiPinState = Literal["approved", "pending", "rejected"]
"""The choices of ``MCPToolPin.state``.

A test fails if the two differ.
"""


class MCPClientApiOAuthConfig(AccountApiModel):
    """An oauth2 MCPClient's OAuth settings, from its manifest's ``spec.config.oauth``."""

    scope: Optional[str] = Field(
        default=None,
        description="The scopes to request, separated by spaces. By default, those the MCP server asks for.",
    )
    client_id: Optional[str] = Field(
        default=None,
        description=(
            "The client id that the authorization server issued to Smarter, for a server without Dynamic Client "
            "Registration. By default, Smarter registers itself."
        ),
    )
    client_secret: Optional[str] = Field(
        default=None,
        description="The name of the Smarter Secret that holds the client secret of client_id, if it has one.",
    )


class MCPClientApiOAuthServer(AccountApiModel):
    """What Smarter learned when an MCPClient was authorized: its authorization server, and its client there."""

    resource: str = Field(description="The resource that the tokens are bound to (RFC 8707).")
    issuer: str = Field(description="The authorization server's issuer.")
    authorization_endpoint: str = Field(description="The authorization server's authorization endpoint.")
    token_endpoint: str = Field(description="The authorization server's token endpoint.")
    scope: Optional[str] = Field(default=None, description="The scopes that were requested.")
    client_id: str = Field(description="Smarter's client id at the authorization server.")
    client_secret: Optional[str] = Field(
        default=None,
        description="The name of the Smarter Secret that holds the client secret, if the client has one.",
    )
    token_endpoint_auth_method: str = Field(
        default="none",
        description="How Smarter authenticates at the token endpoint: none, client_secret_post or client_secret_basic.",
    )
    iss_parameter_supported: bool = Field(
        default=False,
        description="Whether the authorization server sends iss in its redirect (RFC 9207), which is then required.",
    )


class MCPClientApiOAuth(AccountApiModel):
    """
    An MCPClient's ``oauth`` field: its manifest's settings, and its authorization server once it is authorized.

    It is stored as this model dumps it, and never holds a token: see :mod:`smarter.apps.backoffice.mcpclient.oauth`.
    """

    config: MCPClientApiOAuthConfig = Field(default_factory=MCPClientApiOAuthConfig)
    server: Optional[MCPClientApiOAuthServer] = None

    @classmethod
    def of(cls, mcpclient: "MCPClient") -> "MCPClientApiOAuth":
        """
        Return an MCPClient's OAuth settings and state.

        :param mcpclient: The MCPClient.
        :returns: Its ``oauth`` field, validated.
        """
        oauth = cls.model_validate(mcpclient.oauth or {})
        return oauth


class MCPClientApiMCPClient(AccountApiModel):
    """An MCPClient: a :class:`smarter.apps.backoffice.mcpclient.models.MCPClient`.

    Its credentials are their Secret's name.
    """

    id: int = Field(..., description="The row's primary key.")
    hashed_id: str = Field(..., description="The MCPClient's hashed id, which its urls use.")
    created_at: Optional[datetime] = Field(None, description="TimestampedModel.created_at.")
    updated_at: Optional[datetime] = Field(None, description="TimestampedModel.updated_at.")
    name: str = Field(..., description="MetaDataModel.name, in snake_case.")
    description: Optional[str] = Field(None, description="MetaDataModel.description.")
    version: Optional[str] = Field(None, description="MetaDataModel.version, e.g. 1.0.0.")
    tags: list[str] = Field(default_factory=list, description="MetaDataModel.tags, by name.")
    annotations: MetaDataApiAnnotations = Field(None, description="MetaDataModel.annotations.")
    sharing: SAMSharing = Field(..., description="MetaDataWithOwnershipModel.sharing: who may see it.")
    user_profile: AccountApiUserProfile = Field(..., description="The MCPClient's owner.")
    can_delete: bool = Field(
        ...,
        description="Whether the requesting user may delete the MCPClient now: they own it, and nothing uses it.",
    )
    credentials: Optional[str] = Field(
        None, description="The name of the Secret that holds the credential, never its value."
    )
    manifest_url: str = Field(..., description="The url of the MCPClient's manifest in the web console.")
    detail_url: Optional[str] = Field(
        None,
        description="The url of the MCPClient's detail in the web console: its manifest, the resources that it uses, "
        "and those that use it.",
    )
    ready: bool = Field(..., description="Whether the MCPClient is configured completely.")
    rfc1034_compliant_name: Optional[str] = Field(None, description="The name, as a DNS label.")
    transport: Optional[MCPClientApiTransport] = Field(None, description="The MCP transport.")
    endpoint_url: Optional[str] = Field(None, description="The url of the MCP server's endpoint.")
    command: Optional[str] = Field(None, description="The command of a stdio server.")
    headers: Optional[dict[str, JsonValue]] = Field(None, description="Non-secret http headers to send to the server.")
    timeout: int = Field(..., ge=0, description="Seconds to wait for the server.")
    auth_type: MCPClientApiAuthType = Field(..., description="How to authenticate with the server.")
    api_key_header: str = Field(..., description="The http header that carries an api_key credential.")
    allowed_tools: Optional[list[str]] = Field(None, description="Glob patterns of the tools to offer the LLM.")
    allowed_resources: Optional[list[str]] = Field(None, description="Glob patterns of the resources the LLM may read.")
    include_instructions: bool = Field(..., description="Whether the server's instructions join the system prompt.")
    pin_tools: bool = Field(
        ..., description="Whether the LLM is offered only approved definitions of the tools and instructions."
    )
    require_confirmation: Optional[list[str]] = Field(
        None, description="Glob patterns of the tools that run only after the user allows each call."
    )
    require_approval: Optional[list[str]] = Field(
        None,
        description="Glob patterns of the tools whose every call waits for an approver of the LLMClient's account.",
    )
    confirm_destructive: bool = Field(
        ..., description="Whether the user is also asked before each call of a tool that isn't marked read-only."
    )
    send_user_id: bool = Field(
        ...,
        description=(
            "Whether the id of the chat's signed-in user is sent to the MCP server with each tool call, and its tools "
            "are offered only in authenticated sessions."
        ),
    )
    trust_next_catalog: bool = Field(
        ...,
        description=(
            "Whether the definitions of the next catalog read from the server are approved on sight: true for a "
            "new MCPClient, and after its connection settings change."
        ),
    )
    cache_ttl: int = Field(..., ge=0, description="Seconds to cache the server's catalog.")
    is_active: bool = Field(..., description="Whether LLMClients use the MCPClient.")
    status: MCPClientApiConnectionStatus = Field(..., description="The result of the last connection.")
    priority: int = Field(..., ge=0, description="The order of an LLMClient's MCPClients. Lower runs first.")
    protocol_version: Optional[str] = Field(None, description="The MCP protocol version that the server negotiated.")
    server_name: Optional[str] = Field(None, description="The name that the server reported.")
    server_version: Optional[str] = Field(None, description="The version that the server reported.")
    tools: Optional[list[str]] = Field(None, description="The names of the tools offered, as of the last connection.")
    last_connected_at: Optional[datetime] = Field(None, description="When the platform last connected.")
    last_error: Optional[str] = Field(None, description="The error of the last failed connection.")
    oauth: MCPClientApiOAuth = Field(
        default_factory=MCPClientApiOAuth,
        description="An oauth2 MCPClient's OAuth settings, and its authorization server once it is authorized.",
    )
    authorize_url: Optional[str] = Field(
        None,
        description=(
            "For an oauth2 MCPClient, the console url that authorizes it: it redirects the browser to the MCP "
            "server's authorization server, and back to the MCPClient's manifest page."
        ),
    )

    @staticmethod
    def authorize_url_of(mcpclient: "MCPClient") -> Optional[str]:
        """
        Return the console url that authorizes an oauth2 MCPClient, or None for any other authType.

        :param mcpclient: The MCPClient.
        :type mcpclient: smarter.apps.backoffice.mcpclient.models.MCPClient
        :returns: The url's path.
        """
        # pylint: disable=import-outside-toplevel
        from django.urls import reverse

        from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames

        if mcpclient.auth_type != "oauth2":
            return None
        path = reverse(
            f"{MCPClientReverseNames.namespace}:{MCPClientReverseNames.oauth_authorize}",
            kwargs={"hashed_id": mcpclient.hashed_id},
        )
        return path

    @classmethod
    def from_model(cls, mcpclient: "MCPClient", user: object = None) -> "MCPClientApiMCPClient":
        """
        The contract's model of an MCPClient.

        :param mcpclient: The row, whose ``user_profile`` and ``credentials`` should be fetched with it.
        :type mcpclient: smarter.apps.backoffice.mcpclient.models.MCPClient
        :param user: The requesting user, for ``can_delete``. None may delete nothing.
        :type user: object
        :returns: The model.
        :rtype: MCPClientApiMCPClient
        """
        # pylint: disable=import-outside-toplevel
        from django.urls import reverse

        from smarter.apps.backoffice.dashboard.console_pages import resource_detail_url
        from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.const import (
            MANIFEST_KIND as MCPCLIENT_KIND,
        )
        from smarter.apps.backoffice.mcpclient.urls import MCPClientReverseNames

        return cls(
            id=mcpclient.pk,
            hashed_id=mcpclient.hashed_id,
            created_at=mcpclient.created_at,
            updated_at=mcpclient.updated_at,
            name=mcpclient.name,
            description=mcpclient.description,
            version=mcpclient.version,
            tags=[tag.name for tag in mcpclient.tags.all()],
            annotations=mcpclient.annotations,
            sharing=mcpclient.sharing,  # type: ignore[arg-type]
            user_profile=AccountApiUserProfile.from_model(mcpclient.user_profile),
            can_delete=user_can_delete(mcpclient, MCPCLIENT_KIND, user),
            credentials=mcpclient.credentials.name if mcpclient.credentials else None,
            detail_url=resource_detail_url(MCPCLIENT_KIND, mcpclient.record_locator),
            manifest_url=reverse(
                f"{MCPClientReverseNames.namespace}:{MCPClientReverseNames.detailview}",
                kwargs={"hashed_id": mcpclient.hashed_id},
            ),
            ready=mcpclient.ready,
            rfc1034_compliant_name=mcpclient.rfc1034_compliant_name,
            transport=mcpclient.transport,  # type: ignore[arg-type]
            endpoint_url=mcpclient.endpoint_url,
            command=mcpclient.command,
            headers=mcpclient.headers,
            timeout=mcpclient.timeout,
            auth_type=mcpclient.auth_type,  # type: ignore[arg-type]
            api_key_header=mcpclient.api_key_header,
            allowed_tools=mcpclient.allowed_tools,
            allowed_resources=mcpclient.allowed_resources,
            include_instructions=mcpclient.include_instructions,
            pin_tools=mcpclient.pin_tools,
            require_confirmation=mcpclient.require_confirmation,
            require_approval=mcpclient.require_approval,
            confirm_destructive=mcpclient.confirm_destructive,
            send_user_id=mcpclient.send_user_id,
            trust_next_catalog=mcpclient.trust_next_catalog,
            cache_ttl=mcpclient.cache_ttl,
            is_active=mcpclient.is_active,
            status=mcpclient.status,  # type: ignore[arg-type]
            priority=mcpclient.priority,
            protocol_version=mcpclient.protocol_version,
            server_name=mcpclient.server_name,
            server_version=mcpclient.server_version,
            tools=mcpclient.tools,
            last_connected_at=mcpclient.last_connected_at,
            last_error=mcpclient.last_error,
            oauth=MCPClientApiOAuth.of(mcpclient),
            authorize_url=cls.authorize_url_of(mcpclient),
        )


class MCPClientApiStatus(AccountApiModel):
    """An MCPClient's connection to its MCP server: the result of the last connection, and what the server reported."""

    name: str = Field(..., description="The MCPClient's name.")
    status: MCPClientApiConnectionStatus = Field(..., description="The result of the last connection.")
    protocol_version: Optional[str] = Field(None, description="The MCP protocol version that the server negotiated.")
    server_name: Optional[str] = Field(None, description="The name that the server reported.")
    server_version: Optional[str] = Field(None, description="The version that the server reported.")
    last_connected: Optional[datetime] = Field(None, description="When the platform last connected.")
    last_error: Optional[str] = Field(None, description="The error of the last failed connection.")
    tools: list[str] = Field(..., description="The names of the tools offered, as of the last connection.")

    @classmethod
    def from_model(cls, mcpclient: "MCPClient") -> "MCPClientApiStatus":
        """
        The connection status of an MCPClient.

        :param mcpclient: The row.
        :type mcpclient: smarter.apps.backoffice.mcpclient.models.MCPClient
        :returns: The model.
        :rtype: MCPClientApiStatus
        """
        return cls(
            name=mcpclient.name,
            status=mcpclient.status,  # type: ignore[arg-type]
            protocol_version=mcpclient.protocol_version,
            server_name=mcpclient.server_name,
            server_version=mcpclient.server_version,
            last_connected=mcpclient.last_connected_at,
            last_error=mcpclient.last_error,
            tools=mcpclient.tools or [],
        )


class MCPClientApiStatusError(MCPClientApiStatus):
    """A failed connection to an MCP server: the error, beside the MCPClient's connection status."""

    detail: str = Field(..., description="The error, for a person.")


class MCPClientApiTool(AccountApiModel):
    """A tool that an MCP server offers, and that the MCPClient allows."""

    name: str = Field(..., description="The tool's name, which an LLM calls it by.")
    title: Optional[str] = Field(None, description="The tool's title, for a person.")
    description: str = Field("", description="What the tool does, for the LLM.")
    input_schema: dict[str, JsonValue] = Field(..., description="The JSON Schema of the tool's arguments.")
    read_only: Optional[bool] = Field(None, description="Whether the server says the tool changes nothing.")
    destructive: Optional[bool] = Field(None, description="Whether the server says the tool may destroy data.")

    @classmethod
    def from_tool(cls, tool: "MCPToolInfo") -> "MCPClientApiTool":
        """
        The contract's model of a tool from an MCP server's catalog.

        :param tool: The tool.
        :type tool: smarter.apps.backoffice.mcpclient.connection.MCPToolInfo
        :returns: The model.
        :rtype: MCPClientApiTool
        """
        return cls(
            name=tool.name,
            title=tool.title,
            description=tool.description,
            input_schema=tool.input_schema,
            read_only=tool.read_only,
            destructive=tool.destructive,
        )


class MCPClientApiTools(AccountApiModel):
    """An MCPClient's connection status, its server's instructions, and the tools that it offers the LLM."""

    name: str = Field(..., description="The MCPClient's name.")
    status: MCPClientApiConnectionStatus = Field(..., description="The result of the last connection.")
    protocol_version: Optional[str] = Field(None, description="The MCP protocol version that the server negotiated.")
    server_name: Optional[str] = Field(None, description="The name that the server reported.")
    server_version: Optional[str] = Field(None, description="The version that the server reported.")
    last_connected: Optional[datetime] = Field(None, description="When the platform last connected.")
    last_error: Optional[str] = Field(None, description="The error of the last failed connection.")
    instructions: Optional[str] = Field(None, description="The server's instructions for the LLM.")
    tools: list[MCPClientApiTool] = Field(..., description="The tools that the MCPClient allows.")

    @classmethod
    def from_catalog(
        cls, mcpclient: "MCPClient", catalog: "MCPServerCatalog", tools: list["MCPToolInfo"]
    ) -> "MCPClientApiTools":
        """
        The tools of an MCPClient, from its server's catalog.

        :param mcpclient: The row.
        :type mcpclient: smarter.apps.backoffice.mcpclient.models.MCPClient
        :param catalog: The server's catalog.
        :type catalog: smarter.apps.backoffice.mcpclient.connection.MCPServerCatalog
        :param tools: The catalog's tools that the MCPClient allows.
        :type tools: list[smarter.apps.backoffice.mcpclient.connection.MCPToolInfo]
        :returns: The model.
        :rtype: MCPClientApiTools
        """
        status = MCPClientApiStatus.from_model(mcpclient)
        return cls(
            **status.model_dump(exclude={"tools"}),
            instructions=catalog.instructions,
            tools=[MCPClientApiTool.from_tool(tool) for tool in tools],
        )


class MCPClientApiToolResult(AccountApiModel):
    """The result of a call of an MCPClient's tool, as text for an LLM."""

    name: str = Field(..., description="The MCPClient's name.")
    tool: str = Field(..., description="The tool's name.")
    is_error: bool = Field(..., description="Whether the tool reported an error.")
    content: str = Field(..., description="The tool's result, as text. Binary content is described, not included.")

    @classmethod
    def from_result(cls, mcpclient: "MCPClient", tool: str, result: "MCPToolResult") -> "MCPClientApiToolResult":
        """
        The contract's model of a tool call's result.

        :param mcpclient: The row.
        :type mcpclient: smarter.apps.backoffice.mcpclient.models.MCPClient
        :param tool: The tool's name.
        :type tool: str
        :param result: The result.
        :type result: smarter.apps.backoffice.mcpclient.connection.MCPToolResult
        :returns: The model.
        :rtype: MCPClientApiToolResult
        """
        return cls(name=mcpclient.name, tool=tool, is_error=result.is_error, content=result.text)


class MCPClientApiPin(AccountApiModel):
    """One definition of an MCP server's tool, or of its instructions, and whether the LLM may be offered it."""

    id: int = Field(..., description="The pin's id, which approve and reject take.")
    kind: MCPClientApiPinKind = Field(..., description="What the definition is of: a tool, or the instructions.")
    name: str = Field(..., description="The tool's name, as the server reports it. Empty for instructions.")
    fingerprint: str = Field(..., description="The SHA-256 of the definition's canonical JSON.")
    definition: dict[str, JsonValue] = Field(..., description="What the server said, as the LLM would read it.")
    previous_definition: Optional[dict[str, JsonValue]] = Field(
        None, description="The newest other approved definition of the same tool or instructions, to compare with."
    )
    state: MCPClientApiPinState = Field(..., description="approved, pending (awaits a decision) or rejected.")
    decided_by: Optional[str] = Field(
        None, description="The username of who approved or rejected it, or null if it was approved on first sight."
    )
    decided_at: Optional[datetime] = Field(None, description="When it was approved or rejected.")
    created_at: Optional[datetime] = Field(None, description="When Smarter first read the definition.")

    @classmethod
    def from_model(cls, pin: "MCPToolPin") -> "MCPClientApiPin":
        """
        The contract's model of a pin.

        :param pin: The row.
        :type pin: smarter.apps.backoffice.mcpclient.models.MCPToolPin
        :returns: The model.
        :rtype: MCPClientApiPin
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.mcpclient.pins import previous_definition

        decided_by = None
        if pin.decided_by is not None:
            decided_by = pin.decided_by.username
        previous = None
        if pin.state != "approved":
            previous = previous_definition(pin)
        return cls(
            id=pin.pk,
            kind=pin.kind,  # type: ignore[arg-type]
            name=pin.name,
            fingerprint=pin.fingerprint,
            definition=pin.definition,
            previous_definition=previous,
            state=pin.state,  # type: ignore[arg-type]
            decided_by=decided_by,
            decided_at=pin.decided_at,
            created_at=pin.created_at,
        )


class MCPClientApiPins(AccountApiModel):
    """An MCPClient's pinned definitions: the approved ones, and those that await a decision or were rejected."""

    name: str = Field(..., description="The MCPClient's name.")
    pin_tools: bool = Field(
        ..., description="Whether the LLM is offered only approved definitions. If false, nothing is pinned."
    )
    pending: int = Field(..., ge=0, description="How many of the MCPClient's definitions await a decision.")
    pins: list[MCPClientApiPin] = Field(..., description="The pins, newest first.")

    @classmethod
    def from_pins(cls, mcpclient: "MCPClient", pins: list["MCPToolPin"]) -> "MCPClientApiPins":
        """
        The pins of an MCPClient.

        :param mcpclient: The row.
        :type mcpclient: smarter.apps.backoffice.mcpclient.models.MCPClient
        :param pins: Its pins, newest first: all of them, or those of one state.
        :type pins: list[smarter.apps.backoffice.mcpclient.models.MCPToolPin]
        :returns: The model.
        :rtype: MCPClientApiPins
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.mcpclient.models import MCPToolPin, MCPToolPinState

        models = [MCPClientApiPin.from_model(pin) for pin in pins]
        # all of the MCPClient's pending definitions, also when pins is only those of another state.
        pending = MCPToolPin.objects.filter(mcpclient=mcpclient, state=MCPToolPinState.PENDING).count()
        return cls(name=mcpclient.name, pin_tools=mcpclient.pin_tools, pending=pending, pins=models)


MCPCLIENT_API_MODELS = (
    MCPClientApiMCPClient,
    MCPClientApiStatus,
    MCPClientApiStatusError,
    MCPClientApiTools,
    MCPClientApiToolResult,
    MCPClientApiPin,
    MCPClientApiPins,
)
"""The models whose JSON Schemas the Smarter api's OpenAPI document includes.

Their dependencies are included with them.
"""

__all__ = [
    "MCPCLIENT_API_MODELS",
    "MCPClientApiAuthType",
    "MCPClientApiConnectionStatus",
    "MCPClientApiMCPClient",
    "MCPClientApiOAuth",
    "MCPClientApiOAuthConfig",
    "MCPClientApiOAuthServer",
    "MCPClientApiPin",
    "MCPClientApiPinKind",
    "MCPClientApiPinState",
    "MCPClientApiPins",
    "MCPClientApiStatus",
    "MCPClientApiStatusError",
    "MCPClientApiTool",
    "MCPClientApiToolResult",
    "MCPClientApiTools",
    "MCPClientApiTransport",
]
