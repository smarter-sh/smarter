"""
URL configuration for the Catalog app's endpoints in the web console's api.

These are mounted at ``/api/web/catalog/``, and the Catalog list page's React app calls them. See
:mod:`smarter.apps.backoffice.api.web` and :mod:`smarter.apps.frontoffice.catalog.views.listview.api`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path, re_path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.catalog.const import namespace
from smarter.apps.frontoffice.catalog.views.listview.api import (
    CatalogListApiCloneView,
    CatalogListApiDeleteView,
    CatalogListApiRenameView,
    CatalogListApiView,
)
from smarter.common.utils import to_snake_case

app_name = namespace


class CatalogApiWebReverseNames:
    """
    The names of the urls of the Catalog app's endpoints in the web console's api, to pass to ``reverse()``.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(CatalogApiWebReverseNames.namespace, CatalogApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(CatalogListApiView.__name__)
    listview_all = to_snake_case(CatalogListApiView.__name__) + "_all"
    clone = to_snake_case(CatalogListApiCloneView.__name__)
    delete = to_snake_case(CatalogListApiDeleteView.__name__)
    rename = to_snake_case(CatalogListApiRenameView.__name__)


urlpatterns = [
    path("listview/", CatalogListApiView.as_view(), name=CatalogApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        CatalogListApiView.as_view(),
        name=CatalogApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:catalog_id>/<str:new_name>/",
        CatalogListApiCloneView.as_view(),
        name=CatalogApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:catalog_id>/",
        CatalogListApiDeleteView.as_view(),
        name=CatalogApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:catalog_id>/<str:new_name>/",
        CatalogListApiRenameView.as_view(),
        name=CatalogApiWebReverseNames.rename,
    ),
]
