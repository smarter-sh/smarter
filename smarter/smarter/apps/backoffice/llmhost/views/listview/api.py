# pylint: disable=W0613
"""
The api of the web console's LLMHost and LLMHostCompute lists: the lists, and their clone, rename and delete actions.

The pages, search and sorting are those of every resource list: see :mod:`smarter.apps.core.account.api.web.listview`.
This module says which models and columns they use.
"""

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
    Return a page of the LLMHosts that the user may read, as JSON.

    See :class:`~smarter.apps.core.account.api.web.listview.SmarterListApiView` for the query string and the response.
    """

    model = LLMHost
    serializer_class = LLMHostSerializer
    listview_cache_kind = "LLMHost"
    sort_fields = SORT_FIELDS


class LLMHostListApiActionMixin(SmarterListApiActionView):
    """
    What the clone, rename and delete views of LLMHosts have in common: the model, and the caches to clear.

    Each view adds one action of :mod:`smarter.apps.core.account.api.web.listview.actions`.
    """

    model = LLMHost
    serializer_class = LLMHostSerializer
    id_kwarg = "llmhost_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Clear the user's cached LLMHosts, after an action changed them.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_llmhosts_for_user_profile(user_profile=user_profile)


class LLMHostListApiCloneView(LLMHostListApiActionMixin, SmarterListApiCloneView):
    """Clone an LLMHost that the user may read."""


class LLMHostListApiDeleteView(LLMHostListApiActionMixin, SmarterListApiDeleteView):
    """Delete an LLMHost that the user owns."""


class LLMHostListApiRenameView(LLMHostListApiActionMixin, SmarterListApiRenameView):
    """Rename an LLMHost that the user owns."""


class LLMHostComputeListApiView(SmarterListApiView):
    """
    Return a page of the LLMHostComputes that the user may read, as JSON.

    They are the user's own, and those shared with them, e.g. the built-in ones, which the Smarter admin owns.
    """

    model = LLMHostCompute
    serializer_class = LLMHostComputeSerializer
    listview_cache_kind = "LLMHostCompute"
    sort_fields = COMPUTE_SORT_FIELDS


class LLMHostComputeListApiActionMixin(SmarterListApiActionView):
    """
    What the clone, rename and delete views of LLMHostComputes have in common: the model, and the caches to clear.

    Each view adds one action of :mod:`smarter.apps.core.account.api.web.listview.actions`.
    """

    model = LLMHostCompute
    serializer_class = LLMHostComputeSerializer
    id_kwarg = "llmhost_compute_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Clear the user's cached LLMHostComputes, after an action changed them.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_llmhost_computes_for_user_profile(user_profile=user_profile)


class LLMHostComputeListApiCloneView(LLMHostComputeListApiActionMixin, SmarterListApiCloneView):
    """
    Clone an LLMHostCompute that the user may read: its spec, but not its node group.

    Smarter creates the clone's node group when an LLMHost first needs one of its nodes.
    """


class LLMHostComputeListApiDeleteView(LLMHostComputeListApiActionMixin, SmarterListApiDeleteView):
    """
    Delete an LLMHostCompute that the user owns, and its node group, unless LLMHosts use it.

    Its pre_delete receiver deletes the node group.
    """


class LLMHostComputeListApiRenameView(LLMHostComputeListApiActionMixin, SmarterListApiRenameView):
    """Rename an LLMHostCompute that the user owns.

    Its rename() refuses while its node group exists, or LLMHosts use it.
    """
