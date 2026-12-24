"""
The Catalog list page, ``/catalog/``, which the single-page console serves (ADR-035).

The console renders ``@smarter/catalog-list``'s list at the page's path, and the list calls the Catalog list api,
:mod:`smarter.apps.frontoffice.catalog.views.listview.api`. The page keeps its view class, named after the list api's, which
:func:`smarter.apps.core.account.api.web.listview.registry.listview_registry` pairs it with, so that the dashboard's global search links to it.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class CatalogListView(ConsoleAppView):
    """The Catalog list page: the single-page console's, at the path that Django served it at."""
