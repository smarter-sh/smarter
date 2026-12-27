"""
The base classes of the apis of the web console's resource lists: a page of resources, and the actions on a row.

The console has a list for each kind of resource, such as LLMClients or Secrets, and they all work the same way. An
app therefore only names its model and its serializer in a few small subclasses, and this package does the rest. Each
list's endpoints are under ``/api/web/<app>/``: see :mod:`smarter.apps.backoffice.api.web`.

**What it provides**

- :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView`: return one page of the resources that
  the user may see.
- :class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiCloneView`,
  :class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiRenameView` and
  :class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiDeleteView`: the actions on one row.
- :func:`~smarter.apps.core.account.api.web.listview.registry.listview_registry`: every list of the console, which the
  search on the dashboard and the user data export go through.

**How it works**

For example, the Guardrail list is these two pieces of code:

.. code-block:: python

    # an app's receivers.py, which its AppConfig.ready() imports, so that the Celery workers
    # invalidate the list too
    connect_listview_cache("Guardrail", "guardrail.Guardrail", "llmclient.LLMClientGuardrails")

    # the app's views/listview/api.py
    class GuardrailListApiView(SmarterListApiView):
        model = Guardrail
        serializer_class = GuardrailSerializer
        listview_cache_kind = "Guardrail"

When the console requests a page, the view builds the whole response and stores it in Redis, with
:func:`~cache_results.decorators.cache_results`. The next request for the same page by the same user costs a few cache
reads, instead of a query and the serialization of each resource.

**When a cached page is replaced**

The cache key of a page includes three *generations*, values from
:func:`~smarter.lib.django.listview_cache.listview_cache_generation` that change when they are invalidated:

- the list's generation, which changes whenever a resource that the list shows is saved or deleted: see
  :func:`~smarter.lib.django.listview_cache.connect_listview_cache`;
- the user's generation of the list, which changes when the user requests a fresh list with ``invalidate_cache=true``;
- the generation of every list, :data:`~smarter.lib.django.listview_cache.LISTVIEW_CACHE_ALL`, which changes whenever
  something that any list may show does, such as a user's profile, an account, or a resource's tags or annotations.

After a change, the earlier pages are no longer read, and they expire after
``smarter_settings.subsystem_cache_listview_expiration`` seconds. Invalidating a list therefore takes a single cache
delete, however many users and pages it has.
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
