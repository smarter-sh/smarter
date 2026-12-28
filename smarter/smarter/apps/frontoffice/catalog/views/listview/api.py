"""
The Catalog list's apis: one page of the list, and the clone, rename and delete actions of its rows.

They are routed in the web console's api, at ``/api/web/catalog/`` (:mod:`smarter.apps.frontoffice.catalog.api.web.urls`), and
the Catalog list page's React app calls them.
"""

from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.serializers import CatalogSerializer

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "currency": "currency",
}
"""The columns of the Catalog list that it may be sorted by, and the fields that sort them."""


class CatalogListApiView(SmarterListApiView):
    """
    Return one page of the Catalogs that the authenticated user owns, that are shared with them, or both.

    See :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView`.
    """

    model = Catalog
    serializer_class = CatalogSerializer
    listview_cache_kind = "Catalog"
    sort_fields = SORT_FIELDS


class CatalogListApiActionMixin(SmarterListApiActionView):
    """The model, serializer and cache of the Catalog list, for the views of its clone, rename and delete actions."""

    model = Catalog
    serializer_class = CatalogSerializer
    id_kwarg = "catalog_id"


class CatalogListApiCloneView(CatalogListApiActionMixin, SmarterListApiCloneView):
    """Clone a Catalog that the user may read."""


class CatalogListApiDeleteView(CatalogListApiActionMixin, SmarterListApiDeleteView):
    """Delete a Catalog that the user owns."""


class CatalogListApiRenameView(CatalogListApiActionMixin, SmarterListApiRenameView):
    """Rename a Catalog that the user owns."""
