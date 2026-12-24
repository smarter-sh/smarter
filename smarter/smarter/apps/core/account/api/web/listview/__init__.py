"""
Cached pages for the list apis of the React list views in the Smarter web console.

Every resource list, e.g. the LLMClient or Secret list, asks its Django list api for one page of
its resources at a time (see :mod:`smarter.apps.core.platform.pagination`). :class:`SmarterListApiView` is
the base class of those apis (:mod:`~smarter.apps.core.account.api.web.listview.views`). It builds the page's whole response once, and caches it in Redis
with :func:`~cache_results.decorators.cache_results`, per user and per page, so that the next request for
the same page costs a few cache reads instead of a query and a serializer per resource.

The cached pages stay correct because their cache key includes three *generations*, each a value
from :func:`~smarter.lib.django.listview_cache.listview_cache_generation` that changes when it is
invalidated:

- the list's generation, e.g. ``LLMClient``'s, which changes whenever a resource that the list
  shows is saved or deleted (see :func:`~smarter.lib.django.listview_cache.connect_listview_cache`);
- the user's generation of the list, which changes when the user asks for a fresh list, with the
  list api's ``invalidate_cache=true``;
- the generation of every list, :data:`~smarter.lib.django.listview_cache.LISTVIEW_CACHE_ALL`, which changes whenever a change can
  alter what any list shows, such as a user's profile, an account, or a resource's tags or annotations.

A new generation leaves the previous pages unread, until they expire after
``smarter_settings.subsystem_cache_listview_expiration`` seconds. So invalidating a list is a single cache
delete, however many users and pages it has.

.. code-block:: python

    # an app's receivers.py, which its AppConfig.ready() imports, so that the Celery workers
    # invalidate the list too
    connect_listview_cache("Guardrail", "guardrail.Guardrail", "llmclient.LLMClientGuardrails")

    # the app's views/listview/api.py
    class GuardrailListApiView(SmarterListApiView):
        model = Guardrail
        serializer_class = GuardrailSerializer
        listview_cache_kind = "Guardrail"
"""

from .actions import (
    SmarterListActionRefusedError,
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from .cache import ListviewPageRequest, cached_listview_page
from .registry import LISTVIEW_PAGE_SUFFIX, ListviewEntry, listview_registry
from .views import OWNERSHIP_FILTERS, SmarterListApiView

__all__ = [
    "LISTVIEW_PAGE_SUFFIX",
    "OWNERSHIP_FILTERS",
    "ListviewEntry",
    "ListviewPageRequest",
    "SmarterListActionRefusedError",
    "SmarterListApiActionView",
    "SmarterListApiCloneView",
    "SmarterListApiDeleteView",
    "SmarterListApiRenameView",
    "SmarterListApiView",
    "cached_listview_page",
    "listview_registry",
]
