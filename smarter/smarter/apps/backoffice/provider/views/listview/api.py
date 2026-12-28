# pylint: disable=W0613
"""
The web console's api for the Provider list: the list itself, and its clone, rename and delete actions.

The behavior that all of the console's lists share is in :mod:`smarter.apps.core.account.api.web.listview`. The urls are
in :mod:`smarter.apps.backoffice.provider.api.web.urls`, and the page that shows the list is
:mod:`smarter.apps.backoffice.provider.views.listview.view`.
"""

from smarter.apps.backoffice.provider.caching import (
    invalidate_all_cached_providers_for_user_profile,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.serializers import ProviderSerializer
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
    "apiKey": "api_key__name",
}
"""The columns of the Provider list that it may be sorted by, and the fields that sort them."""


class ProviderListApiView(SmarterListApiView):
    """
    Return the Providers that the signed-in user may read, as JSON, for the Provider list page.

    The url may restrict the list to the user's own Providers, ``owned``, or to those of other people, ``shared``. The
    list can be sorted by any of :data:`SORT_FIELDS`.
    """

    model = Provider
    serializer_class = ProviderSerializer
    listview_cache_kind = "Provider"
    sort_fields = SORT_FIELDS
    select_related = ("api_key__user_profile__user", "api_key__user_profile__account", "tos_accepted_by")
    prefetch_related = ("api_key__tags",)


class ProviderListApiActionMixin(SmarterListApiActionView):
    """
    What the clone, rename and delete actions of the Provider list share: the model, its serializer and its cache.

    A url names the Provider by its id, as ``provider_id``.
    """

    model = Provider
    serializer_class = ProviderSerializer
    id_kwarg = "provider_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Discard the user's cached Providers, after an action changed one of them.

        :param user_profile: The user profile whose cached Providers are discarded.
        """
        invalidate_all_cached_providers_for_user_profile(user_profile=user_profile)


class ProviderListApiCloneView(ProviderListApiActionMixin, SmarterListApiCloneView):
    """Clone a Provider that the user may read."""


class ProviderListApiDeleteView(ProviderListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Provider that the user owns."""


class ProviderListApiRenameView(ProviderListApiActionMixin, SmarterListApiRenameView):
    """Rename a Provider that the user owns."""
