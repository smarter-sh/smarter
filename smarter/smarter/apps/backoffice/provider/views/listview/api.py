# pylint: disable=W0613
"""
This module contains views to implement the React.

Provider list view in the Smarter Dashboard.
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
    Render the provider list view for the Smarter Workbench web console.

    This view displays all providers available to the authenticated user as cards, providing a quick overview and access to provider details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each provider, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
    """

    model = Provider
    serializer_class = ProviderSerializer
    listview_cache_kind = "Provider"
    sort_fields = SORT_FIELDS
    select_related = ("api_key__user_profile__user", "api_key__user_profile__account", "tos_accepted_by")
    prefetch_related = ("api_key__tags",)


class ProviderListApiActionMixin(SmarterListApiActionView):
    """The Provider list's resource, for its clone, rename and delete apis."""

    model = Provider
    serializer_class = ProviderSerializer
    id_kwarg = "provider_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached Providers."""
        invalidate_all_cached_providers_for_user_profile(user_profile=user_profile)


class ProviderListApiCloneView(ProviderListApiActionMixin, SmarterListApiCloneView):
    """Clone a Provider that the user may read."""


class ProviderListApiDeleteView(ProviderListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Provider that the user owns."""


class ProviderListApiRenameView(ProviderListApiActionMixin, SmarterListApiRenameView):
    """Rename a Provider that the user owns."""
