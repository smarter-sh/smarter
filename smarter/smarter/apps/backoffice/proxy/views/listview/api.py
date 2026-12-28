# pylint: disable=W0613
"""
The api of the web console's Proxy list, which the ``@smarter/proxy-list`` React package calls.

- :class:`ProxyListApiView`: the Proxies that the user may read, filtered by ownership, and paged, searched and sorted.
- :class:`ProxyListApiCloneView`, :class:`ProxyListApiRenameView` and :class:`ProxyListApiDeleteView`: the actions of a
  Proxy of the list.

The base classes, in :mod:`smarter.apps.core.account.api.web.listview`, implement the paging, the caching and the
permissions.
"""

from smarter.apps.backoffice.proxy.caching import (
    invalidate_all_cached_proxies_for_user_profile,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.serializers import ProxySerializer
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "providerName": "provider__name",
}
"""The columns of the Proxy list that it may be sorted by, and the fields that sort them."""


class ProxyListApiView(SmarterListApiView):
    """
    Return a page of the Proxies that the signed-in user may read.

    The url's last part filters them by ownership: ``owned``, ``shared``, or ``all``, the default. The query parameters
    are ``page``, ``page_size``, ``search``, ``ordering`` (a column of :data:`SORT_FIELDS`) and ``invalidate_cache``.

    The response is ``{"user": ..., "admin": ..., "objects": [...], "pagination": {...}}``. Its objects are serialized
    by :class:`~smarter.apps.backoffice.proxy.serializers.ProxySerializer`, and its pagination is described by
    :func:`~smarter.apps.core.platform.pagination.paginate_listview`.
    """

    model = Proxy
    serializer_class = ProxySerializer
    listview_cache_kind = "Proxy"
    sort_fields = SORT_FIELDS


class ProxyListApiActionMixin(SmarterListApiActionView):
    """The Proxy list's model and caches, for the views that clone, rename and delete a Proxy."""

    model = Proxy
    serializer_class = ProxySerializer
    id_kwarg = "proxy_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Clear the cached Proxies of a user, so that the list shows the change.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_proxies_for_user_profile(user_profile=user_profile)


class ProxyListApiCloneView(ProxyListApiActionMixin, SmarterListApiCloneView):
    """Clone a Proxy that the user may read."""


class ProxyListApiDeleteView(ProxyListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Proxy that the user owns."""


class ProxyListApiRenameView(ProxyListApiActionMixin, SmarterListApiRenameView):
    """Rename a Proxy that the user owns."""
