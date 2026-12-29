"""
The urls of the Catalog app's pages in the web console, mounted at ``/catalog/``.

- ``/catalog/``: the list of Catalogs.
- ``/catalog/catalogs/<hashed_id>/``: a Catalog's manifest.

The endpoints that the list page's React app calls are at ``/api/web/catalog/``
(:mod:`smarter.apps.frontoffice.catalog.api.web.urls`).
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailview import CatalogDetailView
from .views.listview.view import CatalogListView

app_name = namespace


class CatalogReverseNames:
    """The names of the urls of the Catalog app's pages, to pass to ``reverse()``."""

    namespace = namespace

    detailview = to_snake_case(CatalogDetailView.__name__)
    listview = to_snake_case(CatalogListView.__name__)


urlpatterns = [
    path("catalogs/<str:hashed_id>/", CatalogDetailView.as_view(), name=CatalogReverseNames.detailview),
    path("", CatalogListView.as_view(), name=CatalogReverseNames.listview),
]
