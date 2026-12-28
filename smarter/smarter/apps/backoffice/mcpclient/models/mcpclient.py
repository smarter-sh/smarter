"""
The MCPClient model: a connection to a remote MCP server.

An MCPClient connects Smarter to a server of the `Model Context Protocol <https://modelcontextprotocol.io>`_ (MCP),
whose tools LLMClients offer to the LLM. A row holds the settings of the manifest's ``spec.config``, and what Smarter
learned from the last connection. The broker,
:class:`~smarter.apps.backoffice.mcpclient.manifest.brokers.mcpclient.SAMMCPClientBroker`, converts between a row and a
manifest.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with Lawrence
    McDaniel as co-author.
"""

import hashlib
from typing import Optional

from django.db import models

from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.const import (
    DEFAULT_API_KEY_HEADER,
    DEFAULT_CACHE_TTL,
    DEFAULT_PRIORITY,
    DEFAULT_TIMEOUT,
)
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
)
from smarter.apps.core.secret.models import Secret
from smarter.lib import json, logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])


class MCPTransport(models.TextChoices):
    """
    The transports with which an MCPClient can reach its MCP server.

    :class:`~smarter.apps.backoffice.mcpclient.manifest.enum.SAMMCPClientTransport` is the same list for manifests.
    """

    STDIO = "stdio", "Stdio (local subprocess)"
    """A local subprocess.

    Reserved: the manifest rejects it, because Smarter runs no MCP servers.
    """

    SSE = "sse", "Server-Sent Events"
    """The legacy HTTP+SSE transport."""

    HTTP = "http", "Streamable HTTP"
    """Streamable HTTP, the default."""


class MCPAuthType(models.TextChoices):
    """
    How an MCPClient authenticates with its MCP server.

    :class:`~smarter.apps.backoffice.mcpclient.manifest.enum.SAMMCPClientAuthType` is the same list for manifests, and
    says how each credential is sent.
    """

    NONE = "none", "None"
    """The server needs no credential."""

    API_KEY = "api_key", "API Key"
    """The credential is sent in the header that ``api_key_header`` names."""

    OAUTH2 = "oauth2", "OAuth 2.0"
    """An OAuth access token is sent as a bearer token."""

    BEARER_TOKEN = "bearer_token", "Bearer Token"
    """The credential is sent as a bearer token."""


class MCPConnectionStatus(models.TextChoices):
    """
    The result of an MCPClient's last connection to its MCP server.

    A save that changes the connection settings resets it to :attr:`UNCONFIGURED`.
    """

    UNCONFIGURED = "unconfigured", "Unconfigured"
    """Smarter has not connected with the current settings yet."""

    CONNECTED = "connected", "Connected"
    """The last connection succeeded."""

    DISCONNECTED = "disconnected", "Disconnected"
    """Reserved: nothing sets it."""

    ERROR = "error", "Error"
    """The last connection failed, or the OAuth authorization must be repeated: ``last_error`` says why."""


class MCPClient(MetaDataWithOwnershipModel):
    """
    A connection to a remote MCP server, whose tools LLMClients offer to the LLM.

    The connection, authentication and capability scope fields are set by the MCPClient manifest's ``spec.config``. The
    status fields record the result of the last connection to the MCP server, and are set by
    :func:`smarter.apps.backoffice.mcpclient.tasks.refresh.refresh_mcpclient` and whenever the server's catalog is
    fetched.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "MCPClients"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="mcpclient_mcpclient_unique"),
        ]

    # --- connection ---
    transport = models.CharField(max_length=16, choices=MCPTransport, default=MCPTransport.HTTP, blank=True, null=True)
    endpoint_url = models.URLField(
        max_length=2048,
        blank=True,
        null=True,
        help_text="The https URL of the MCP server's endpoint.",
    )
    command = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="Reserved for the stdio transport, which is not supported.",
    )
    headers = models.JSONField(
        default=dict,
        blank=True,
        null=True,
        help_text="Non-secret HTTP headers to send to the MCP server.",
    )
    timeout = models.PositiveSmallIntegerField(
        default=DEFAULT_TIMEOUT,
        help_text="Seconds to wait for the MCP server to connect and respond.",
    )

    # --- auth ---
    auth_type = models.CharField(max_length=16, choices=MCPAuthType, default=MCPAuthType.NONE)
    credentials = models.ForeignKey(
        Secret,
        on_delete=models.SET_NULL,
        help_text="The Secret containing the credential. Required unless auth_type is none.",
        blank=True,
        null=True,
    )
    api_key_header = models.CharField(
        max_length=64,
        default=DEFAULT_API_KEY_HEADER,
        help_text="The HTTP header that carries an api_key credential.",
    )
    oauth = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "An oauth2 MCPClient's OAuth settings from its manifest, and what Smarter learned when it was authorized: "
            "its authorization server's endpoints and its client id. Never a token: see "
            "smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiOAuth."
        ),
    )
    oauth_refresh_token = models.ForeignKey(
        Secret,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "The Secret that holds an authorized oauth2 MCPClient's refresh token, which Smarter creates. The access "
            "token is in its credentials Secret."
        ),
        blank=True,
        null=True,
    )

    # --- capability scope ---
    allowed_tools = models.JSONField(
        default=list,
        blank=True,
        null=True,
        help_text="Glob patterns of the tool names to offer the LLM; empty = all tools the server advertises.",
    )
    allowed_resources = models.JSONField(
        default=list,
        blank=True,
        null=True,
        help_text="Glob patterns of the resource URIs that the LLM may read; empty = none.",
    )
    include_instructions = models.BooleanField(
        default=True,
        help_text="Add the MCP server's instructions to the system prompt.",
    )
    pin_tools = models.BooleanField(
        default=True,
        help_text=(
            "Offer the LLM a tool, and the server's instructions, only in a definition that was approved. A changed "
            "or new definition waits for approval."
        ),
    )
    require_confirmation = models.JSONField(
        default=list,
        blank=True,
        null=True,
        help_text="Glob patterns of the tools that run only after the user allows each call.",
    )
    require_approval = models.JSONField(
        default=list,
        blank=True,
        null=True,
        help_text="Glob patterns of the tools whose every call waits for an approver of the LLMClient's account.",
    )
    confirm_destructive = models.BooleanField(
        default=True,
        help_text=(
            "Also ask the user before each call of a tool that the server doesn't mark read-only, or marks "
            "destructive."
        ),
    )
    send_user_id = models.BooleanField(
        default=False,
        help_text=(
            "Send the id of the chat's signed-in user to the MCP server with each tool call, and offer its tools only "
            "in authenticated sessions."
        ),
    )
    trust_next_catalog = models.BooleanField(
        default=True,
        help_text=(
            "Approve the definitions of the next catalog that Smarter reads from the server: true for a new "
            "MCPClient, and after its connection settings change."
        ),
    )
    cache_ttl = models.PositiveIntegerField(
        default=DEFAULT_CACHE_TTL,
        help_text="Seconds to cache the MCP server's tools, instructions and capabilities. 0 disables caching.",
    )

    # --- lifecycle ---
    is_active = models.BooleanField(default=True)
    status = models.CharField(
        max_length=16,
        choices=MCPConnectionStatus,
        default=MCPConnectionStatus.UNCONFIGURED,
    )
    priority = models.PositiveSmallIntegerField(
        default=DEFAULT_PRIORITY,
        help_text="The order in which an LLMClient's MCPClients are offered to the LLM; lower runs first.",
    )

    # --- last connection ---
    protocol_version = models.CharField(
        max_length=16,
        blank=True,
        null=True,
        help_text="Negotiated MCP protocol version from the last successful handshake.",
    )
    server_name = models.CharField(
        max_length=255, blank=True, null=True, help_text="The name that the MCP server reported."
    )
    server_version = models.CharField(
        max_length=64, blank=True, null=True, help_text="The version that the MCP server reported."
    )
    tools = models.JSONField(
        default=list,
        blank=True,
        null=True,
        help_text="The names of the tools offered to the LLM, as of the last successful connection.",
    )
    last_connected_at = models.DateTimeField(
        blank=True, null=True, help_text="When Smarter last connected to the MCP server."
    )
    last_error = models.TextField(blank=True, null=True, help_text="The error of the last failed connection, if any.")

    #: The owner's and the refresh token's ids: the foreign keys' columns, which Django adds. Declared for type checkers.
    user_profile_id: int
    oauth_refresh_token_id: Optional[int]

    _forgotten_refresh_token_id: Optional[int] = None
    """The refresh token's Secret that :meth:`forget_oauth_authorization` dropped, which :meth:`save` deletes."""

    CONNECTION_FIELDS = (
        "transport",
        "endpoint_url",
        "headers",
        "timeout",
        "auth_type",
        "credentials_id",
        "api_key_header",
        "allowed_tools",
        "allowed_resources",
    )
    """The fields that determine what the MCP server returns, and so its cached catalog."""

    @property
    def fingerprint(self) -> str:
        """
        Return a hash of the fields that determine the MCP server's catalog.

        The cached catalog is keyed by it, so that changing any of the :attr:`CONNECTION_FIELDS` invalidates the cache,
        while recording the status of a connection does not.

        :returns: A 16-character hexadecimal hash.
        """
        data = {field: getattr(self, field, None) for field in self.CONNECTION_FIELDS}
        return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:16]

    DISCOVERED_FIELDS = (
        "protocol_version",
        "server_name",
        "server_version",
        "last_connected_at",
        "last_error",
    )
    """The fields that describe the last connection, which a change of connection settings makes stale."""

    def _connection_changed(self) -> bool:
        """
        Return whether any of the :attr:`CONNECTION_FIELDS` differs from the saved row.

        :returns: True if the MCPClient is saved and its connection settings changed, otherwise False.
        """
        if not self.pk:
            return False
        saved = type(self).objects.filter(pk=self.pk).first()
        return saved is not None and saved.fingerprint != self.fingerprint

    def _endpoint_changed(self) -> bool:
        """
        Return whether the saved row has another ``endpoint_url``.

        :returns: True if the MCPClient is saved and its endpoint changed, otherwise False.
        """
        if not self.pk:
            return False
        saved_url = type(self).objects.filter(pk=self.pk).values_list("endpoint_url", flat=True).first()
        if saved_url is None:
            return False
        changed = saved_url != self.endpoint_url
        return changed

    def forget_oauth_authorization(self) -> None:
        """
        Forget what an OAuth authorization learned: the authorization server, the client id and the refresh token.

        The settings from the manifest stay. The refresh token's Secret, which Smarter created, is deleted once the
        MCPClient is saved. The access token stays in the credentials Secret, which the manifest's author chose, until
        the next authorization.
        """
        oauth = dict(self.oauth or {})
        oauth.pop("server", None)
        self.oauth = oauth
        if self.oauth_refresh_token_id is not None:
            self._forgotten_refresh_token_id = self.oauth_refresh_token_id
        self.oauth_refresh_token = None

    def save(self, *args, **kwargs):
        """
        Save the MCPClient, and forget what it discovered if its connection settings changed.

        Its status, tools and server details describe the last server that it connected to. When, for example, its
        ``endpoint_url`` changes, they no longer describe its server, so they are reset until the refresh that
        ``post_save`` queues connects to the new one.

        A new ``endpoint_url`` also forgets the OAuth authorization (:meth:`forget_oauth_authorization`): the tokens
        were issued for the old server.

        Whoever changes the connection settings chooses the server, or the tools, anew, so the definitions of the next
        catalog are approved on sight (``trust_next_catalog``), as a new MCPClient's are. See
        :mod:`smarter.apps.backoffice.mcpclient.pins`.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``. The fields that are reset are added to ``update_fields``, if it is
            given.
        """
        if self._endpoint_changed():
            # a token is bound to its server (RFC 8707): another server needs another authorization.
            self.forget_oauth_authorization()
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"oauth", "oauth_refresh_token"}
        if self._connection_changed():
            self.status = MCPConnectionStatus.UNCONFIGURED
            self.tools = []
            self.trust_next_catalog = True
            for field in self.DISCOVERED_FIELDS:
                setattr(self, field, None)
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {
                    "status",
                    "tools",
                    "trust_next_catalog",
                    *self.DISCOVERED_FIELDS,
                }
        super().save(*args, **kwargs)
        forgotten = self._forgotten_refresh_token_id
        if forgotten is not None:
            Secret.objects.filter(pk=forgotten).delete()
            self._forgotten_refresh_token_id = None

    @property
    def credential_name(self) -> Optional[str]:
        """
        Return the name of the credentials Secret.

        :returns: The name, or None if the MCPClient has no credentials.
        """
        return self.credentials.name if self.credentials else None


__all__ = ["MCPClient", "MCPTransport", "MCPAuthType", "MCPConnectionStatus"]
