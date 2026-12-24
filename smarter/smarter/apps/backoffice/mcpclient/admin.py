# pylint: disable=W0212
"""
Admin configuration for the mcpclient app.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import (
    MCPClient,
    MCPToolPin,
)

logger = logging.getSmarterLogger(__name__)


class MCPClientAdmin(SmarterCustomerModelAdmin):
    """
    MCPClient model admin.

    This is a primary Smarter resource, that descends directly from
    MetaDataWithOwnershipModel. Visibility of MCPClients is determined by ownership
    and role. MCPClients are configured with manifests, so the connection status
    fields, which Smarter records when it connects to the MCP server, are read only.
    """

    model = MCPClient

    readonly_fields = (
        "created_at",
        "updated_at",
        "status",
        "protocol_version",
        "server_name",
        "server_version",
        "tools",
        "last_connected_at",
        "last_error",
        "trust_next_catalog",
    )
    list_display = [
        "name",
        "user_profile",
        "transport",
        "endpoint_url",
        "auth_type",
        "is_active",
        "priority",
        "status",
        "last_connected_at",
        "updated_at",
    ]
    list_filter = ["transport", "auth_type", "is_active", "status"]
    search_fields = ["name", "endpoint_url", "server_name"]
    ordering = ["-updated_at"]

    def get_queryset(self, request):
        """Visibility is determined by ownership and role."""
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(id__in=MCPClient.objects.with_ownership_permission_for(user=user).values("id"))


class MCPToolPinAdmin(SmarterCustomerModelAdmin):
    """
    MCPToolPin model admin: the pinned definitions of MCP servers' tools, read only.

    Smarter records them when it reads a server's catalog, and an MCPClient's owner approves or
    rejects them with the MCPClient api, which journals the decision. Visibility follows the
    MCPClient's ownership.
    """

    model = MCPToolPin

    readonly_fields = (
        "mcpclient",
        "kind",
        "name",
        "fingerprint",
        "definition",
        "state",
        "decided_by",
        "decided_at",
        "created_at",
        "updated_at",
    )
    list_display = ["mcpclient", "kind", "name", "state", "decided_by", "decided_at", "created_at"]
    list_filter = ["kind", "state"]
    search_fields = ["name", "mcpclient__name", "fingerprint"]
    ordering = ["-created_at"]

    def has_add_permission(self, request, obj=None):
        """Pins are recorded by Smarter, never added by hand."""
        return False

    def has_change_permission(self, request, obj=None):
        """Pins are decided with the MCPClient api, which journals the decision."""
        return False

    def get_queryset(self, request):
        """Visibility is determined by the MCPClient's ownership and role."""
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        owned = MCPClient.objects.with_ownership_permission_for(user=user).values("id")
        return qs.filter(mcpclient_id__in=owned)


smarter_restricted_admin_site.register(MCPClient, MCPClientAdmin)
smarter_restricted_admin_site.register(MCPToolPin, MCPToolPinAdmin)
