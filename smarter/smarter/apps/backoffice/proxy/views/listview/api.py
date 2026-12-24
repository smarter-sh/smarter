# pylint: disable=W0613
"""This module contains views to implement the React Proxy list view in the Smarter Dashboard."""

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
    The JSON API of the web console's Proxy list view.

    Returns a page of the Proxies that the user owns, that are shared with them, or both,
    according to ``ownership_filter``: ``owned``, ``shared`` or ``all``.

    Query parameters: ``page``, ``page_size``, ``search``, ``ordering`` (a column of
    :data:`SORT_FIELDS`) and ``invalidate_cache``.

    :returns: ``{"user": ..., "admin": ..., "objects": [...], "pagination": {...}}``, where objects are
        serialized by :class:`~smarter.apps.backoffice.proxy.serializers.ProxySerializer`, and pagination is
        described by :func:`~smarter.apps.core.platform.pagination.paginate_listview`.
    :rtype: JsonResponse
    """

    model = Proxy
    serializer_class = ProxySerializer
    listview_cache_kind = "Proxy"
    sort_fields = SORT_FIELDS


class ProxyListApiActionMixin(SmarterListApiActionView):
    """The Proxy list's resource, for its clone, rename and delete apis."""

    model = Proxy
    serializer_class = ProxySerializer
    id_kwarg = "proxy_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached Proxies."""
        invalidate_all_cached_proxies_for_user_profile(user_profile=user_profile)


class ProxyListApiCloneView(ProxyListApiActionMixin, SmarterListApiCloneView):
    """Clone a Proxy that the user may read."""


class ProxyListApiDeleteView(ProxyListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Proxy that the user owns."""


class ProxyListApiRenameView(ProxyListApiActionMixin, SmarterListApiRenameView):
    """Rename a Proxy that the user owns."""
