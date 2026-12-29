"""
URL configuration of the vectorsearch app's endpoints in the web console's api, at ``/api/web/vectorsearch/``.

The console's Vectorsearch list page calls them, with the browser's Django session and CSRF token: the list, its clone,
delete and rename actions (:mod:`smarter.apps.backoffice.vectorsearch.views.listview.api`), and the usage reports
(:mod:`smarter.apps.backoffice.vectorsearch.api.web.reports`). See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.backoffice.vectorsearch.const import namespace
from smarter.apps.backoffice.vectorsearch.views.listview.api import (
    VectorsearchListApiCloneView,
    VectorsearchListApiDeleteView,
    VectorsearchListApiRenameView,
    VectorsearchListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

from .reports import urls as reports_web_urls

app_name = namespace


class VectorsearchApiWebReverseNames:
    """
    The url names of the vectorsearch app's endpoints in the web console's api.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(VectorsearchApiWebReverseNames.namespace, VectorsearchApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"
    """The endpoints' full namespace, under the web console api's."""

    listview = to_snake_case(VectorsearchListApiView.__name__)
    """The list of the Vectorsearches that the user owns, that are shared with them, or both."""

    listview_all = to_snake_case(VectorsearchListApiView.__name__) + "_all"
    """The list of every Vectorsearch that the user may read."""

    clone = to_snake_case(VectorsearchListApiCloneView.__name__)
    """The endpoint that clones a Vectorsearch."""

    delete = to_snake_case(VectorsearchListApiDeleteView.__name__)
    """The endpoint that deletes a Vectorsearch."""

    rename = to_snake_case(VectorsearchListApiRenameView.__name__)
    """The endpoint that renames a Vectorsearch."""


urlpatterns = [
    path("listview/", VectorsearchListApiView.as_view(), name=VectorsearchApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        VectorsearchListApiView.as_view(),
        name=VectorsearchApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:vectorsearch_id>/<str:new_name>/",
        VectorsearchListApiCloneView.as_view(),
        name=VectorsearchApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:vectorsearch_id>/",
        VectorsearchListApiDeleteView.as_view(),
        name=VectorsearchApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:vectorsearch_id>/<str:new_name>/",
        VectorsearchListApiRenameView.as_view(),
        name=VectorsearchApiWebReverseNames.rename,
    ),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
]
