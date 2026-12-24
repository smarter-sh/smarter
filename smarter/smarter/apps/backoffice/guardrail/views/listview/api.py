# pylint: disable=W0613
"""
This module contains views to implement the React.

Guardrail list view in the Smarter Dashboard.
"""

from smarter.apps.backoffice.guardrail.caching import (
    invalidate_all_cached_guardrails_for_user_profile,
)
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.serializers import GuardrailSerializer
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
    "stage": "stage",
    "category": "category",
}
"""The columns of the Guardrail list that it may be sorted by, and the fields that sort them."""


class GuardrailListApiView(SmarterListApiView):
    """
    Render the guardrail list view for the Smarter Workbench web console.

    This view displays all guardrails available to the authenticated user as cards, providing a quick overview and access to guardrail details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each guardrail, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
    """

    model = Guardrail
    serializer_class = GuardrailSerializer
    listview_cache_kind = "Guardrail"
    sort_fields = SORT_FIELDS


class GuardrailListApiActionMixin(SmarterListApiActionView):
    """The Guardrail list's resource, for its clone, rename and delete apis."""

    model = Guardrail
    serializer_class = GuardrailSerializer
    id_kwarg = "guardrail_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached Guardrails."""
        invalidate_all_cached_guardrails_for_user_profile(user_profile=user_profile)


class GuardrailListApiCloneView(GuardrailListApiActionMixin, SmarterListApiCloneView):
    """Clone a Guardrail that the user may read."""


class GuardrailListApiDeleteView(GuardrailListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Guardrail that the user owns."""


class GuardrailListApiRenameView(GuardrailListApiActionMixin, SmarterListApiRenameView):
    """Rename a Guardrail that the user owns."""
