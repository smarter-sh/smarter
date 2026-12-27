# pylint: disable=W0613
"""
The api of the web console's Guardrail list: the list itself, and its clone, rename and delete actions.

The list's pages, search and sorting are those of every resource list: see
:mod:`smarter.apps.core.account.api.web.listview`. This module says which model and columns they use.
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "stage": "stage",
    "category": "category",
}
"""The columns of the Guardrail list that it may be sorted by, and the fields that sort them."""


class GuardrailListApiView(SmarterListApiView):
    """
    Return a page of the Guardrails that the user may read, as JSON.

    See :class:`~smarter.apps.core.account.api.web.listview.SmarterListApiView` for the query string and the response.
    """

    model = Guardrail
    serializer_class = GuardrailSerializer
    listview_cache_kind = "Guardrail"
    sort_fields = SORT_FIELDS


class GuardrailListApiActionMixin(SmarterListApiActionView):
    """
    What the clone, rename and delete views have in common: the model, and the caches to clear.

    Each view adds one action of :mod:`smarter.apps.core.account.api.web.listview.actions`.
    """

    model = Guardrail
    serializer_class = GuardrailSerializer
    id_kwarg = "guardrail_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Clear the user's cached Guardrails, after an action changed them.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_guardrails_for_user_profile(user_profile=user_profile)


class GuardrailListApiCloneView(GuardrailListApiActionMixin, SmarterListApiCloneView):
    """Clone a Guardrail that the user may read."""


class GuardrailListApiDeleteView(GuardrailListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Guardrail that the user owns."""


class GuardrailListApiRenameView(GuardrailListApiActionMixin, SmarterListApiRenameView):
    """Rename a Guardrail that the user owns."""
