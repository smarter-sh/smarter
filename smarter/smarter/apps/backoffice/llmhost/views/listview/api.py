# pylint: disable=W0613
"""
This module contains views to implement the React.

LLMHost and LLMHostCompute list views in the Smarter Dashboard.
"""

from django.db import models

from smarter.apps.backoffice.llmhost.caching import (
    invalidate_all_cached_llmhost_computes_for_user_profile,
    invalidate_all_cached_llmhosts_for_user_profile,
)
from smarter.apps.backoffice.llmhost.models import LLMHost, LLMHostCompute
from smarter.apps.backoffice.llmhost.serializers import (
    LLMHostComputeSerializer,
    LLMHostSerializer,
)
from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListActionRefusedError,
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_HOST_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "isActive": "is_active",
}
"""The columns of the LLMHost list that it may be sorted by, and the fields that sort them."""

COMPUTE_SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "instanceType": "instance_type",
    "gpuCount": "gpu_count",
    "cpu": "cpu",
    "pricePerHour": "price_per_hour",
}
"""The columns of the LLMHostCompute list that it may be sorted by, and the fields that sort them."""


class LLMHostListApiView(SmarterListApiView):
    """
    Render the llmhost list view for the Smarter Workbench web console.

    This view displays all llmhosts available to the authenticated user as cards, providing a quick overview and access to llmhost details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each llmhost, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
    """

    model = LLMHost
    serializer_class = LLMHostSerializer
    listview_cache_kind = "LLMHost"
    sort_fields = SORT_FIELDS


class LLMHostListApiActionMixin(SmarterListApiActionView):
    """The LLMHost list's resource, for its clone, rename and delete apis."""

    model = LLMHost
    serializer_class = LLMHostSerializer
    id_kwarg = "llmhost_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached LLMHosts."""
        invalidate_all_cached_llmhosts_for_user_profile(user_profile=user_profile)


class LLMHostListApiCloneView(LLMHostListApiActionMixin, SmarterListApiCloneView):
    """Clone an LLMHost that the user may read."""


class LLMHostListApiDeleteView(LLMHostListApiActionMixin, SmarterListApiDeleteView):
    """Delete an LLMHost that the user owns."""


class LLMHostListApiRenameView(LLMHostListApiActionMixin, SmarterListApiRenameView):
    """Rename an LLMHost that the user owns."""


class LLMHostComputeListApiView(SmarterListApiView):
    """Return the LLMHostComputes available to the authenticated user, for the React list view in the Smarter Workbench web console: their own, and those shared with them, e.g. the built-in LLMHostComputes, which the Smarter admin owns."""

    model = LLMHostCompute
    serializer_class = LLMHostComputeSerializer
    listview_cache_kind = "LLMHostCompute"
    sort_fields = COMPUTE_SORT_FIELDS


class LLMHostComputeListApiActionMixin(SmarterListApiActionView):
    """The LLMHostCompute list's resource, for its clone, rename and delete apis."""

    model = LLMHostCompute
    serializer_class = LLMHostComputeSerializer
    id_kwarg = "llmhost_compute_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached LLMHostComputes."""
        invalidate_all_cached_llmhost_computes_for_user_profile(user_profile=user_profile)


class LLMHostComputeListApiCloneView(LLMHostComputeListApiActionMixin, SmarterListApiCloneView):
    """
    Clone an LLMHostCompute that the user may read: its spec, but not its node group.

    Smarter creates the clone's node group when an LLMHost first needs one of its nodes.
    """


class LLMHostComputeListApiDeleteView(LLMHostComputeListApiActionMixin, SmarterListApiDeleteView):
    """Delete an LLMHostCompute that the user owns, and its node group, unless LLMHosts use it."""

    def delete_row(self, row: models.Model) -> str:
        """
        Delete an LLMHostCompute, unless LLMHosts use it.

        Its pre_delete receiver deletes the node group.

        :param row: The LLMHostCompute.
        :returns: The message that confirms it.
        :raises SmarterListActionRefusedError: If LLMHosts use it.
        """
        llmhosts = getattr(row, "llmhosts")
        names = sorted(llmhosts.values_list("name", flat=True))
        if names:
            name = getattr(row, "name")
            raise SmarterListActionRefusedError(
                f"LLMHostCompute {name} cannot be deleted while LLMHosts use it: {', '.join(names)}."
            )
        return super().delete_row(row)


class LLMHostComputeListApiRenameView(LLMHostComputeListApiActionMixin, SmarterListApiRenameView):
    """Rename an LLMHostCompute that the user owns.

    Its rename() refuses while its node group exists, or LLMHosts use it.
    """
