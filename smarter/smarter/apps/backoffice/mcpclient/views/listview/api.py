# pylint: disable=W0613
"""
The web console's api of the MCPClient list page: the list, and the actions on an MCPClient.

- :class:`MCPClientListApiView` returns a page of the MCPClients that the user may read.
- :class:`MCPClientListApiCloneView`, :class:`MCPClientListApiRenameView` and :class:`MCPClientListApiDeleteView` act on
  one of them.

Each view answers with JSON. The urls are in :mod:`smarter.apps.backoffice.mcpclient.api.web.urls`, under
``/api/web/mcpclient/``.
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "isActive": "is_active",
    "priority": "priority",
}
"""The columns of the MCPClient list that it may be sorted by, and the fields that sort them."""


class MCPClientListApiView(SmarterListApiView):
    """
    Return the MCPClients that the signed-in user may read, as JSON, for the MCPClient list page.

    The url may restrict the list to the user's own MCPClients, ``owned``, or to those of other people, ``shared``. The
    list can be sorted by any of :data:`SORT_FIELDS`.
    """

    model = MCPClient
    serializer_class = MCPClientSerializer
    listview_cache_kind = "MCPClient"
    sort_fields = SORT_FIELDS


class MCPClientListApiActionMixin(SmarterListApiActionView):
    """
    The model, serializer and caches that the clone, rename and delete apis of an MCPClient share.

    See :class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiActionView`.
    """

    model = MCPClient
    serializer_class = MCPClientSerializer
    id_kwarg = "mcpclient_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Invalidate the user's cached MCPClient querysets, after an action has changed one of them.

        :param user_profile: The user profile whose querysets are invalidated.
        """
        invalidate_all_cached_mcpclients_for_user_profile(user_profile=user_profile)


class MCPClientListApiCloneView(MCPClientListApiActionMixin, SmarterListApiCloneView):
    """Clone an MCPClient that the user may read."""


class MCPClientListApiDeleteView(MCPClientListApiActionMixin, SmarterListApiDeleteView):
    """Delete an MCPClient that the user owns."""


class MCPClientListApiRenameView(MCPClientListApiActionMixin, SmarterListApiRenameView):
    """Rename an MCPClient that the user owns."""
