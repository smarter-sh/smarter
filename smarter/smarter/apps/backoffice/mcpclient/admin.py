# pylint: disable=W0212
"""
The Django admin of MCPClients and of the pinned definitions of their servers' tools.

Both models are registered with Smarter's restricted admin site, where users see only the rows that they may administer.
See :mod:`smarter.apps.core.account.admin.site`.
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
    The admin of :class:`~smarter.apps.backoffice.mcpclient.models.MCPClient`.

    This is a primary Smarter resource, that descends directly from MetaDataWithOwnershipModel. Visibility of MCPClients
    is determined by ownership and role. MCPClients are configured with manifests, so the connection status fields,
    which Smarter records when it connects to the MCP server, are read only.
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
        """
        Return the MCPClients that the user may administer.

        :param request: The admin request.
        :returns: The MCPClients, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(id__in=MCPClient.objects.with_ownership_permission_for(user=user).values("id"))


class MCPToolPinAdmin(SmarterCustomerModelAdmin):
    """
    The read-only admin of :class:`~smarter.apps.backoffice.mcpclient.models.MCPToolPin`.

    Smarter records them when it reads a server's catalog, and an MCPClient's owner approves or rejects them with the
    MCPClient api, which journals the decision. Visibility follows the MCPClient's ownership.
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
        """
        Return False: Smarter records pins when it reads a server's catalog, and nobody adds one by hand.

        :param request: The admin request.
        :param obj: The pin, which Django passes for some checks.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None):
        """
        Return False: a pin is decided with the MCPClient api, which journals the decision.

        :param request: The admin request.
        :param obj: The pin that is shown, if any.
        :returns: False.
        """
        return False

    def get_queryset(self, request):
        """
        Return the pins of the MCPClients that the user may administer.

        :param request: The admin request.
        :returns: The pins, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        owned = MCPClient.objects.with_ownership_permission_for(user=user).values("id")
        return qs.filter(mcpclient_id__in=owned)


smarter_restricted_admin_site.register(MCPClient, MCPClientAdmin)
smarter_restricted_admin_site.register(MCPToolPin, MCPToolPinAdmin)
