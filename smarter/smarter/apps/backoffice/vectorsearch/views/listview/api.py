# pylint: disable=W0613
"""
This module contains views to implement the React.

Vectorsearch list view in the Smarter Dashboard.
"""

from smarter.apps.backoffice.vectorsearch.caching import (
    invalidate_all_cached_vectorsearchs_for_user_profile,
)
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorsearch.serializers import VectorsearchSerializer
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
    "vectorstore": "vectorstore",
    "searchType": "search_type",
}
"""The columns of the Vectorsearch list that it may be sorted by, and the fields that sort them."""


class VectorsearchListApiView(SmarterListApiView):
    """
    Render the vectorsearch list view for the Smarter Workbench web console.

    This view displays all vectorsearchs available to the authenticated user as cards, providing a quick overview and access to vectorsearch details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each vectorsearch, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
    """

    model = Vectorsearch
    serializer_class = VectorsearchSerializer
    listview_cache_kind = "Vectorsearch"
    sort_fields = SORT_FIELDS


class VectorsearchListApiActionMixin(SmarterListApiActionView):
    """The Vectorsearch list's resource, for its clone, rename and delete apis."""

    model = Vectorsearch
    serializer_class = VectorsearchSerializer
    id_kwarg = "vectorsearch_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached Vectorsearchs."""
        invalidate_all_cached_vectorsearchs_for_user_profile(user_profile=user_profile)


class VectorsearchListApiCloneView(VectorsearchListApiActionMixin, SmarterListApiCloneView):
    """Clone a Vectorsearch that the user may read."""


class VectorsearchListApiDeleteView(VectorsearchListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Vectorsearch that the user owns."""


class VectorsearchListApiRenameView(VectorsearchListApiActionMixin, SmarterListApiRenameView):
    """Rename a Vectorsearch that the user owns."""
