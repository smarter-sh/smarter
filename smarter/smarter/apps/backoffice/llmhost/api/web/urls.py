"""
URL configuration of the llmhost app's endpoints in the web console's api, mounted at ``/api/web/llmhost/``.

They serve the LLMHost list page and, under ``compute/``, the LLMHostCompute list page (see
:mod:`smarter.apps.backoffice.llmhost.views.listview.api`), and the LLMHosts report, under ``reports/``.

The single-page console calls these endpoints with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.backoffice.llmhost.const import namespace
from smarter.apps.backoffice.llmhost.views.listview.api import (
    LLMHostComputeListApiCloneView,
    LLMHostComputeListApiDeleteView,
    LLMHostComputeListApiRenameView,
    LLMHostComputeListApiView,
    LLMHostListApiCloneView,
    LLMHostListApiDeleteView,
    LLMHostListApiRenameView,
    LLMHostListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

from .reports import urls as reports_web_urls

app_name = namespace


class LLMHostApiWebReverseNames:
    """
    The url names of the llmhost app's endpoints in the web console's api.

    The ``compute_`` names are those of the LLMHostCompute list.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(LLMHostApiWebReverseNames.namespace, LLMHostApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(LLMHostListApiView.__name__)
    listview_all = to_snake_case(LLMHostListApiView.__name__) + "_all"
    clone = to_snake_case(LLMHostListApiCloneView.__name__)
    delete = to_snake_case(LLMHostListApiDeleteView.__name__)
    rename = to_snake_case(LLMHostListApiRenameView.__name__)

    compute_listview = to_snake_case(LLMHostComputeListApiView.__name__)
    compute_listview_all = to_snake_case(LLMHostComputeListApiView.__name__) + "_all"
    compute_clone = to_snake_case(LLMHostComputeListApiCloneView.__name__)
    compute_delete = to_snake_case(LLMHostComputeListApiDeleteView.__name__)
    compute_rename = to_snake_case(LLMHostComputeListApiRenameView.__name__)


urlpatterns = [
    path("listview/", LLMHostListApiView.as_view(), name=LLMHostApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        LLMHostListApiView.as_view(),
        name=LLMHostApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:llmhost_id>/<str:new_name>/",
        LLMHostListApiCloneView.as_view(),
        name=LLMHostApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:llmhost_id>/",
        LLMHostListApiDeleteView.as_view(),
        name=LLMHostApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:llmhost_id>/<str:new_name>/",
        LLMHostListApiRenameView.as_view(),
        name=LLMHostApiWebReverseNames.rename,
    ),
    # LLMHostCompute
    path(
        "compute/listview/",
        LLMHostComputeListApiView.as_view(),
        name=LLMHostApiWebReverseNames.compute_listview_all,
    ),
    re_path(
        r"^compute/listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        LLMHostComputeListApiView.as_view(),
        name=LLMHostApiWebReverseNames.compute_listview,
    ),
    path(
        "compute/clone/<int:llmhost_compute_id>/<str:new_name>/",
        LLMHostComputeListApiCloneView.as_view(),
        name=LLMHostApiWebReverseNames.compute_clone,
    ),
    path(
        "compute/delete/<int:llmhost_compute_id>/",
        LLMHostComputeListApiDeleteView.as_view(),
        name=LLMHostApiWebReverseNames.compute_delete,
    ),
    path(
        "compute/rename/<int:llmhost_compute_id>/<str:new_name>/",
        LLMHostComputeListApiRenameView.as_view(),
        name=LLMHostApiWebReverseNames.compute_rename,
    ),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
]
