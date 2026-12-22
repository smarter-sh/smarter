"""
URL configuration for the Proxy app's endpoints in the web console's api.

These are mounted at ``/api/web/proxy/``. The Proxy list page's React app calls the list, clone, delete and
rename endpoints (see :mod:`smarter.apps.backoffice.proxy.views.listview.api`), and the Prompt Passthrough page calls
the list too, and ``passthrough/<name>/<path>`` (see :mod:`smarter.apps.backoffice.proxy.api.web.passthrough`). A
Proxy's report tabs call the reports under ``reports/``, from :mod:`smarter.apps.backoffice.proxy.api.web.reports.urls`, and its
Details tab sets its custom domain with ``custom-domain/<proxy id>/`` (see
:mod:`smarter.apps.backoffice.proxy.api.web.custom_domain`). See
:mod:`smarter.apps.backoffice.api.web`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.backoffice.proxy.api.web.custom_domain import ProxyCustomDomainView
from smarter.apps.backoffice.proxy.api.web.passthrough import ProxyWebPassthroughView
from smarter.apps.backoffice.proxy.api.web.reports import urls as reports_web_urls
from smarter.apps.backoffice.proxy.const import namespace
from smarter.apps.backoffice.proxy.views.listview.api import (
    ProxyListApiCloneView,
    ProxyListApiDeleteView,
    ProxyListApiRenameView,
    ProxyListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

app_name = namespace


class ProxyApiWebReverseNames:
    """
    Reverse view names for the Proxy app's endpoints in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(ProxyApiWebReverseNames.namespace, ProxyApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(ProxyListApiView.__name__)
    listview_all = to_snake_case(ProxyListApiView.__name__) + "_all"
    clone = to_snake_case(ProxyListApiCloneView.__name__)
    delete = to_snake_case(ProxyListApiDeleteView.__name__)
    rename = to_snake_case(ProxyListApiRenameView.__name__)
    passthrough = to_snake_case(ProxyWebPassthroughView.__name__)
    passthrough_root = to_snake_case(ProxyWebPassthroughView.__name__) + "_root"
    custom_domain = to_snake_case(ProxyCustomDomainView.__name__)


urlpatterns = [
    path("listview/", ProxyListApiView.as_view(), name=ProxyApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        ProxyListApiView.as_view(),
        name=ProxyApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:proxy_id>/<str:new_name>/",
        ProxyListApiCloneView.as_view(),
        name=ProxyApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:proxy_id>/",
        ProxyListApiDeleteView.as_view(),
        name=ProxyApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:proxy_id>/<str:new_name>/",
        ProxyListApiRenameView.as_view(),
        name=ProxyApiWebReverseNames.rename,
    ),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
    path(
        "custom-domain/<int:proxy_id>/",
        ProxyCustomDomainView.as_view(),
        name=ProxyApiWebReverseNames.custom_domain,
    ),
    path(
        "passthrough/<str:name>/",
        ProxyWebPassthroughView.as_view(),
        name=ProxyApiWebReverseNames.passthrough_root,
    ),
    path(
        "passthrough/<str:name>/<path:path>",
        ProxyWebPassthroughView.as_view(),
        name=ProxyApiWebReverseNames.passthrough,
    ),
]
