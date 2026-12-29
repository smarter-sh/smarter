"""
Url patterns of the Proxy app's endpoints in the web console's api, mounted at ``/api/web/proxy/``.

- ``listview/``, ``clone/``, ``delete/`` and ``rename/``: the Proxy list. See
  :mod:`smarter.apps.backoffice.proxy.views.listview.api`. The Prompt Passthrough page calls the list too.
- ``passthrough/<name>/<path>``: the requests of the Prompt Passthrough page. See
  :mod:`smarter.apps.backoffice.proxy.api.web.passthrough`.
- ``custom-domain/<proxy id>/``: a Proxy's custom domain, which its Details tab sets. See
  :mod:`smarter.apps.backoffice.proxy.api.web.custom_domain`.
- ``reports/``: the reports of a Proxy's Usage and History tabs. See
  :mod:`smarter.apps.backoffice.proxy.api.web.reports.urls`.

The console calls them with the browser's Django session and CSRF token. See :mod:`smarter.apps.backoffice.api.web` and
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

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

from .custom_domain import ProxyCustomDomainView
from .passthrough import ProxyWebPassthroughView
from .reports import urls as reports_web_urls

app_name = namespace


class ProxyApiWebReverseNames:
    """
    The url names of the Proxy app's endpoints in the web console's api.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(ProxyApiWebReverseNames.namespace, ProxyApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"
    """The full namespace of the urls."""

    listview = to_snake_case(ProxyListApiView.__name__)
    """The Proxy list, filtered by ownership."""

    listview_all = to_snake_case(ProxyListApiView.__name__) + "_all"
    """The whole Proxy list."""

    clone = to_snake_case(ProxyListApiCloneView.__name__)
    """Clone a Proxy."""

    delete = to_snake_case(ProxyListApiDeleteView.__name__)
    """Delete a Proxy."""

    rename = to_snake_case(ProxyListApiRenameView.__name__)
    """Rename a Proxy."""

    passthrough = to_snake_case(ProxyWebPassthroughView.__name__)
    """A path of a Proxy's provider."""

    passthrough_root = to_snake_case(ProxyWebPassthroughView.__name__) + "_root"
    """A Proxy's base URL."""

    custom_domain = to_snake_case(ProxyCustomDomainView.__name__)
    """A Proxy's custom domain."""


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
