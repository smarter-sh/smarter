"""
The urls of the mcpclient app's part of the web console's api, mounted at ``/api/web/mcpclient/``.

- ``listview/``, ``listview/owned/`` and ``listview/shared/``: the MCPClients that the user may read.
- ``clone/<id>/<new name>/``, ``rename/<id>/<new name>/`` and ``delete/<id>/``: the actions on one of them.
- ``reports/``: the usage reports. See :mod:`smarter.apps.backoffice.mcpclient.api.web.reports.urls`.

The views are in :mod:`smarter.apps.backoffice.mcpclient.views.listview.api`. The single-page console calls these
endpoints with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.backoffice.mcpclient.const import namespace
from smarter.apps.backoffice.mcpclient.views.listview.api import (
    MCPClientListApiCloneView,
    MCPClientListApiDeleteView,
    MCPClientListApiRenameView,
    MCPClientListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

from .reports import urls as reports_web_urls

app_name = namespace


class MCPClientApiWebReverseNames:
    """
    The url names of the mcpclient app's part of the web console's api, for ``reverse()``.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(MCPClientApiWebReverseNames.namespace, MCPClientApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(MCPClientListApiView.__name__)
    listview_all = to_snake_case(MCPClientListApiView.__name__) + "_all"
    clone = to_snake_case(MCPClientListApiCloneView.__name__)
    delete = to_snake_case(MCPClientListApiDeleteView.__name__)
    rename = to_snake_case(MCPClientListApiRenameView.__name__)


urlpatterns = [
    path("listview/", MCPClientListApiView.as_view(), name=MCPClientApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        MCPClientListApiView.as_view(),
        name=MCPClientApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:mcpclient_id>/<str:new_name>/",
        MCPClientListApiCloneView.as_view(),
        name=MCPClientApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:mcpclient_id>/",
        MCPClientListApiDeleteView.as_view(),
        name=MCPClientApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:mcpclient_id>/<str:new_name>/",
        MCPClientListApiRenameView.as_view(),
        name=MCPClientApiWebReverseNames.rename,
    ),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
]
