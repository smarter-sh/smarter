"""
Django URL patterns for the catalog app's web console pages.

- ``/catalog/``
- ``/catalog/catalogs/<hashed_id>/``

The endpoints that the list page's React app calls are at ``/api/web/catalog/``
(:mod:`smarter.apps.frontoffice.catalog.api.web.urls`).
"""

from django.urls import path

from smarter.apps.frontoffice.catalog.views.detailview import CatalogDetailView
from smarter.apps.frontoffice.catalog.views.listview.view import CatalogListView
from smarter.common.utils import to_snake_case

from .const import namespace

app_name = namespace


class CatalogReverseNames:
    """Reverse view names for the Catalog app's console pages."""

    namespace = namespace

    detailview = to_snake_case(CatalogDetailView.__name__)
    listview = to_snake_case(CatalogListView.__name__)


urlpatterns = [
    path("catalogs/<str:hashed_id>/", CatalogDetailView.as_view(), name=CatalogReverseNames.detailview),
    path("", CatalogListView.as_view(), name=CatalogReverseNames.listview),
]
