# pylint: disable=W0613
"""
This module contains views to implement the React.

MCPClient list view in the Smarter Dashboard.
"""

from smarter.apps.backoffice.mcpclient.caching import (
    invalidate_all_cached_mcpclients_for_user_profile,
)
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.serializers import MCPClientSerializer
from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "isActive": "is_active",
    "priority": "priority",
}
"""The columns of the MCPClient list that it may be sorted by, and the fields that sort them."""


class MCPClientListApiView(SmarterListApiView):
    """
    Render the mcpclient list view for the Smarter Workbench web console.

    This view displays all mcpclients available to the authenticated user as cards, providing a quick overview and access to mcpclient details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each mcpclient, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
    """

    model = MCPClient
    serializer_class = MCPClientSerializer
    listview_cache_kind = "MCPClient"
    sort_fields = SORT_FIELDS


class MCPClientListApiActionMixin(SmarterListApiActionView):
    """The MCPClient list's resource, for its clone, rename and delete apis."""

    model = MCPClient
    serializer_class = MCPClientSerializer
    id_kwarg = "mcpclient_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached MCPClients."""
        invalidate_all_cached_mcpclients_for_user_profile(user_profile=user_profile)


class MCPClientListApiCloneView(MCPClientListApiActionMixin, SmarterListApiCloneView):
    """Clone an MCPClient that the user may read."""


class MCPClientListApiDeleteView(MCPClientListApiActionMixin, SmarterListApiDeleteView):
    """Delete an MCPClient that the user owns."""


class MCPClientListApiRenameView(MCPClientListApiActionMixin, SmarterListApiRenameView):
    """Rename an MCPClient that the user owns."""
