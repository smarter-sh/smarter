# pylint: disable=W0613,C0302
"""
Smarter.apps.prompt.views.listview.api
======================================

Django class-based API views for managing LLMClients in the Smarter workbench web console.

This module provides API endpoints for listing, cloning, deleting, and renaming LLMClients
associated with the authenticated user, as well as any shared LLMClients. All views require
user authentication and leverage caching for responsiveness.

Classes
-------

- PromptListApiView
    Returns a paginated list of LLMClients accessible to the authenticated user, supporting
    filters for owned, shared, or all LLMClients. Supports cache invalidation and pagination.

- PromptListApiCloneView
    API endpoint for cloning an existing LLMClient. Requires the user to provide a new name.

- PromptListApiDeleteView
    API endpoint for deleting a LLMClient owned by the user.

- PromptListApiRenameView
    API endpoint for renaming a LLMClient owned by the user.

Features
--------

- Requires user authentication for all endpoints.
- Supports filtering LLMClients by ownership (owned, shared, or all).
- Provides pagination, search, sorting and cache invalidation options.
- Returns results as JSON responses.
- Uses Django's class-based views and serializers.

Example Endpoints
-----------------

- ``POST /api/web/prompt/listview/``
- ``POST /api/web/prompt/listview/all/?page=1&page_size=50&invalidate_cache=false``
- ``POST /api/web/prompt/listview/owned/?page=1&page_size=25&invalidate_cache=true``
- ``POST /api/web/prompt/listview/shared/?page=2&page_size=10&invalidate_cache=false``
"""

from django.db.models import Q

from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS
from smarter.apps.frontoffice.llmclient.caching import (
    invalidate_all_cached_llmclients_for_user_profile,
)
from smarter.apps.frontoffice.llmclient.const import LLMCLIENT_LISTVIEW_CACHE_KIND
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.serializers import LLMClientSerializer
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "provider": "provider",
    "defaultModel": "default_model",
}
"""The columns of the LLMClient list that it may be sorted by, and the fields that sort them."""

PENDING_FILTER = "pending"
"""The name of the filter of the LLMClients that aren't deployed yet."""

FILTERS = {
    PENDING_FILTER: Q(deployed=False),
}
"""The named filters of the LLMClient list.

``?filter=pending`` lists the LLMClients that aren't deployed yet, which the dashboard's pending
deployments link opens.
"""


def should_log_verbose(level):
    """Check if logging should be done based on the waffle switch."""
    return smarter_settings.verbose_logging


verbose_logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING], condition_func=should_log_verbose
)


class PromptListApiView(SmarterListApiView):
    """
    List API view of the LLMClients, for the Smarter workbench web console.

    It returns a page of the LLMClients that the authenticated user owns, that are shared with
    them, or both, cached per user. See :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView`.

    Example URL Paths:
        /api/web/prompt/listview/
        /api/web/prompt/listview/all/?page=1&page_size=50&invalidate_cache=false
        /api/web/prompt/listview/owned/?page=1&page_size=25&invalidate_cache=true
        /api/web/prompt/listview/shared/?page=2&page_size=10&search=support&ordering=-name
        /api/web/prompt/listview/all/?filter=pending
    """

    model = LLMClient
    serializer_class = LLMClientSerializer
    listview_cache_kind = LLMCLIENT_LISTVIEW_CACHE_KIND
    sort_fields = SORT_FIELDS
    filters = FILTERS
    select_related = ("custom_domain",)
    prefetch_related = (
        "llmclientextensions_set__extension",
        "llmclientplugin_set__plugin_meta",
        "llmclientmcpclients_set__mcpclient",
        "llmclientvectorsearches_set__vectorsearch",
        "llmclientguardrails_set__guardrail",
        "llmclientapikey_set__api_key",
    )


class PromptListApiActionMixin(SmarterListApiActionView):
    """The LLMClient list's resource, for its clone, rename and delete apis."""

    model = LLMClient
    serializer_class = LLMClientSerializer
    id_kwarg = "llmclient_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached LLMClients."""
        invalidate_all_cached_llmclients_for_user_profile(user_profile=user_profile)


class PromptListApiCloneView(PromptListApiActionMixin, SmarterListApiCloneView):
    """Clone an LLMClient that the user may read."""


class PromptListApiDeleteView(PromptListApiActionMixin, SmarterListApiDeleteView):
    """Delete an LLMClient that the user owns."""


class PromptListApiRenameView(PromptListApiActionMixin, SmarterListApiRenameView):
    """Rename an LLMClient that the user owns."""
