# pylint: disable=W0613
"""
This module contains views to implement the React.

Orchestrator list view in the Smarter Dashboard.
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "isActive": "is_active",
    "strategy": "strategy",
}
"""The columns of the Orchestrator list that it may be sorted by, and the fields that sort them."""


class OrchestratorListApiView(SmarterListApiView):
    """
    Render the orchestrator list view for the Smarter Workbench web console.

    This view displays all orchestrators available to the authenticated user as cards, providing a quick overview and access to orchestrator details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each orchestrator, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
    """

    model = Orchestrator
    serializer_class = OrchestratorSerializer
    listview_cache_kind = "Orchestrator"
    sort_fields = SORT_FIELDS


class OrchestratorListApiActionMixin(SmarterListApiActionView):
    """The Orchestrator list's resource, for its clone, rename and delete apis."""

    model = Orchestrator
    serializer_class = OrchestratorSerializer
    id_kwarg = "orchestrator_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached Orchestrators."""
        invalidate_all_cached_orchestrators_for_user_profile(user_profile=user_profile)


class OrchestratorListApiCloneView(OrchestratorListApiActionMixin, SmarterListApiCloneView):
    """Clone an Orchestrator that the user may read."""


class OrchestratorListApiDeleteView(OrchestratorListApiActionMixin, SmarterListApiDeleteView):
    """Delete an Orchestrator that the user owns."""


class OrchestratorListApiRenameView(OrchestratorListApiActionMixin, SmarterListApiRenameView):
    """Rename an Orchestrator that the user owns."""
