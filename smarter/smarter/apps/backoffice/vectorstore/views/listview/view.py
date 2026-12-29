"""
The Vectorstore list page in the web console, ``/vectorstore/`` (ADR-035).

The single-page console shows ``@smarter/vectorstore-list``'s list, which calls
:mod:`smarter.apps.backoffice.vectorstore.views.listview.api`. The page keeps its own view class, whose name matches the
list API's, because :func:`smarter.apps.core.account.api.web.listview.registry.listview_registry` pairs the two by name,
so that the dashboard's global search can link to the page.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class VectorstoreListView(ConsoleAppView):
    """Serve the single-page console at the path of the Vectorstore list page."""
