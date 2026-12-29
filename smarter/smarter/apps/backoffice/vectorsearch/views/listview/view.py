"""
The web console's list page of Vectorsearches, ``/vectorsearch/``.

The single-page console serves it (ADR-035), and reads the rows from
:mod:`smarter.apps.backoffice.vectorsearch.views.listview.api`.

The view's name must correspond to that of the api's view, ``VectorsearchListApiView``, because
:func:`smarter.apps.core.account.api.web.listview.registry.listview_registry` uses the names to pair them for the global
search.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class VectorsearchListView(ConsoleAppView):
    """The list page of Vectorsearches."""
