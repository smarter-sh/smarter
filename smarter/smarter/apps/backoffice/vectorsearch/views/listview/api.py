# pylint: disable=W0613
"""
The api of the web console's Vectorsearch list: the list, and its clone, rename and delete actions.

The pages, search and sorting are those of every resource list: see :mod:`smarter.apps.core.account.api.web.listview`.
This module says which model and columns they use.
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSEARCH_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "vectorstore": "vectorstore",
    "searchType": "search_type",
}
"""The columns of the Vectorsearch list that it may be sorted by, and the fields that sort them."""


class VectorsearchListApiView(SmarterListApiView):
    """
    Return the Vectorsearches that the signed-in user may read, as JSON, for the console's list page.

    ``GET /api/web/vectorsearch/listview/`` lists them all, and ``listview/owned/`` and ``listview/shared/`` those that
    the user owns, or that are shared with them. The response is described at
    :class:`~smarter.apps.core.account.api.web.listview.SmarterListApiView`.
    """

    model = Vectorsearch
    serializer_class = VectorsearchSerializer
    listview_cache_kind = "Vectorsearch"
    sort_fields = SORT_FIELDS


class VectorsearchListApiActionMixin(SmarterListApiActionView):
    """
    The model, serializer and url argument that the actions of the Vectorsearch list share.

    The clone, delete and rename views below derive from it.
    """

    model = Vectorsearch
    serializer_class = VectorsearchSerializer
    id_kwarg = "vectorsearch_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Clear the user's cached lists of Vectorsearches, after an action changed one.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_vectorsearchs_for_user_profile(user_profile=user_profile)


class VectorsearchListApiCloneView(VectorsearchListApiActionMixin, SmarterListApiCloneView):
    """Clone a Vectorsearch that the user may read."""


class VectorsearchListApiDeleteView(VectorsearchListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Vectorsearch that the user owns."""


class VectorsearchListApiRenameView(VectorsearchListApiActionMixin, SmarterListApiRenameView):
    """Rename a Vectorsearch that the user owns."""
