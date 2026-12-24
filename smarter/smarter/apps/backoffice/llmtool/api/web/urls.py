"""
URL configuration for the LLMTool app's endpoints in the web console's api.

These are mounted at ``/api/web/llmtool/``. The LLMTools list page's React app calls the list,
clone, delete and rename endpoints, and ``listview/extensions/`` for its read-only Extensions tab.
The Extensions pages' React app calls the endpoints under ``extensions/``: see
:mod:`smarter.apps.backoffice.llmtool.extension.api.web.urls`. See also :mod:`smarter.apps.backoffice.api.web` and
:mod:`smarter.apps.backoffice.llmtool.views.listview.api`.
The usage reports of plugins and Extensions are under ``reports/``: :mod:`smarter.apps.backoffice.llmtool.api.web.reports.urls`.
The Approvals page's endpoints are under ``approvals/``: :mod:`smarter.apps.backoffice.llmtool.api.web.approvals.urls`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.backoffice.llmtool.const import namespace
from smarter.apps.backoffice.llmtool.extension.api.web import urls as extension_web_urls
from smarter.apps.backoffice.llmtool.extension.urls import (
    namespace as extension_namespace,
)
from smarter.apps.backoffice.llmtool.views.listview.api import (
    PluginListApiCloneView,
    PluginListApiDeleteView,
    PluginListApiExtensionsView,
    PluginListApiRenameView,
    PluginListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

from .approvals import urls as approvals_web_urls
from .reports import urls as reports_web_urls

app_name = namespace


class PluginApiWebReverseNames:
    """
    Reverse view names for the LLMTool app's endpoints in the web console's api.

    The Extensions pages' endpoints are in
    :class:`smarter.apps.backoffice.llmtool.extension.api.web.urls.ExtensionApiWebReverseNames`.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(PluginApiWebReverseNames.namespace, PluginApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(PluginListApiView.__name__)
    listview_all = to_snake_case(PluginListApiView.__name__) + "_all"
    listview_extensions = to_snake_case(PluginListApiExtensionsView.__name__)
    clone = to_snake_case(PluginListApiCloneView.__name__)
    delete = to_snake_case(PluginListApiDeleteView.__name__)
    rename = to_snake_case(PluginListApiRenameView.__name__)


urlpatterns = [
    path("listview/", PluginListApiView.as_view(), name=PluginApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        PluginListApiView.as_view(),
        name=PluginApiWebReverseNames.listview,
    ),
    path(
        "listview/extensions/",
        PluginListApiExtensionsView.as_view(),
        name=PluginApiWebReverseNames.listview_extensions,
    ),
    path(
        "clone/<int:llmclient_id>/<str:new_name>/",
        PluginListApiCloneView.as_view(),
        name=PluginApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:llmclient_id>/",
        PluginListApiDeleteView.as_view(),
        name=PluginApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:llmclient_id>/<str:new_name>/",
        PluginListApiRenameView.as_view(),
        name=PluginApiWebReverseNames.rename,
    ),
    path("extensions/", include(extension_web_urls, namespace=extension_namespace)),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
    path(
        f"{approvals_web_urls.namespace}/",
        include(approvals_web_urls, namespace=approvals_web_urls.namespace),
    ),
]
