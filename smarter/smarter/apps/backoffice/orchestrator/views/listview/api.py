# pylint: disable=W0613
"""
The api of the web console's Orchestrator list: the list, and its clone, rename and delete actions.

The pages, search and sorting are those of every resource list: see :mod:`smarter.apps.core.account.api.web.listview`.
This module says which model and columns they use.
"""

from smarter.apps.backoffice.orchestrator.caching import (
    invalidate_all_cached_orchestrators_for_user_profile,
)
from smarter.apps.backoffice.orchestrator.models import Orchestrator
from smarter.apps.backoffice.orchestrator.serializers import OrchestratorSerializer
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "isActive": "is_active",
    "strategy": "strategy",
}
"""The columns of the Orchestrator list that it may be sorted by, and the fields that sort them."""


class OrchestratorListApiView(SmarterListApiView):
    """
    Return the Orchestrators that the signed-in user may read, as JSON, for the console's list page.

    ``GET /api/web/orchestrator/listview/`` lists them all, and ``listview/owned/`` and ``listview/shared/`` those that
    the user owns, or that are shared with them. The response is described at
    :class:`~smarter.apps.core.account.api.web.listview.SmarterListApiView`.
    """

    model = Orchestrator
    serializer_class = OrchestratorSerializer
    listview_cache_kind = "Orchestrator"
    sort_fields = SORT_FIELDS


class OrchestratorListApiActionMixin(SmarterListApiActionView):
    """
    The model, serializer and url argument that the actions of the Orchestrator list share.

    The clone, delete and rename views below derive from it.
    """

    model = Orchestrator
    serializer_class = OrchestratorSerializer
    id_kwarg = "orchestrator_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Clear the user's cached lookups of Orchestrators, after an action changed one.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_orchestrators_for_user_profile(user_profile=user_profile)


class OrchestratorListApiCloneView(OrchestratorListApiActionMixin, SmarterListApiCloneView):
    """Clone an Orchestrator that the user may read."""


class OrchestratorListApiDeleteView(OrchestratorListApiActionMixin, SmarterListApiDeleteView):
    """Delete an Orchestrator that the user owns."""


class OrchestratorListApiRenameView(OrchestratorListApiActionMixin, SmarterListApiRenameView):
    """Rename an Orchestrator that the user owns."""
