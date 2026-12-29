# pylint: disable=W0613,C0302
"""
The api of the web console's LLMClient list, which the ``@smarter/llmclient-list`` React package calls.

- :class:`PromptListApiView`: the LLMClients that the user may read, filtered by ownership, and paged, searched and
  sorted.
- :class:`PromptListApiCloneView`, :class:`PromptListApiRenameView` and :class:`PromptListApiDeleteView`: the actions of
  a card of the list.

Every endpoint requires a signed-in user. The base classes, in :mod:`smarter.apps.core.account.api.web.listview`,
implement the paging, the caching and the permissions.

.. code-block:: text

    POST /api/web/prompt/listview/all/?page=1&page_size=50
    POST /api/web/prompt/listview/owned/?page=1&page_size=25&invalidate_cache=true
    POST /api/web/prompt/listview/shared/?page=2&page_size=10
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
    """
    Return whether the module's verbose messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if ``smarter_settings.verbose_logging`` is on.
    """
    return smarter_settings.verbose_logging


verbose_logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING], condition_func=should_log_verbose
)


class PromptListApiView(SmarterListApiView):
    """
    Return a page of the LLMClients that the signed-in user may read.

    The url's last part filters them by ownership: ``owned``, ``shared``, or ``all``, the default. The query string
    pages, searches and sorts them, and ``?filter=pending`` lists those that aren't deployed yet. The result is cached
    per user. See :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView`.

    .. code-block:: text

        POST /api/web/prompt/listview/shared/?page=2&page_size=10&search=support&ordering=-name
        POST /api/web/prompt/listview/all/?filter=pending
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
    """The LLMClient list's model and caches, for the views that clone, rename and delete an LLMClient."""

    model = LLMClient
    serializer_class = LLMClientSerializer
    id_kwarg = "llmclient_id"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Clear the cached LLMClients of a user, so that the list shows the change.

        :param user_profile: The user's profile.
        """
        invalidate_all_cached_llmclients_for_user_profile(user_profile=user_profile)


class PromptListApiCloneView(PromptListApiActionMixin, SmarterListApiCloneView):
    """Clone an LLMClient that the user may read."""


class PromptListApiDeleteView(PromptListApiActionMixin, SmarterListApiDeleteView):
    """Delete an LLMClient that the user owns."""


class PromptListApiRenameView(PromptListApiActionMixin, SmarterListApiRenameView):
    """Rename an LLMClient that the user owns."""
