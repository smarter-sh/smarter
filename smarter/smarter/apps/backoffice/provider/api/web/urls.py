"""
URL configuration for the Provider app's endpoints in the web console's api.

These are mounted at ``/api/web/provider/``, and the Provider list page's React app calls
them. See :mod:`smarter.apps.backoffice.api.web` and :mod:`smarter.apps.backoffice.provider.views.listview.api`. A
Provider's Reports tab calls the reports under ``reports/``, from :mod:`smarter.apps.backoffice.provider.api.web.reports.urls`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.backoffice.provider.api.web.reports import urls as reports_web_urls
from smarter.apps.backoffice.provider.const import namespace
from smarter.apps.backoffice.provider.views.listview.api import (
    ProviderListApiCloneView,
    ProviderListApiDeleteView,
    ProviderListApiRenameView,
    ProviderListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

app_name = namespace


class ProviderApiWebReverseNames:
    """
    Reverse view names for the Provider app's endpoints in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(ProviderApiWebReverseNames.namespace, ProviderApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(ProviderListApiView.__name__)
    listview_all = to_snake_case(ProviderListApiView.__name__) + "_all"
    clone = to_snake_case(ProviderListApiCloneView.__name__)
    delete = to_snake_case(ProviderListApiDeleteView.__name__)
    rename = to_snake_case(ProviderListApiRenameView.__name__)


urlpatterns = [
    path("listview/", ProviderListApiView.as_view(), name=ProviderApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        ProviderListApiView.as_view(),
        name=ProviderApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:provider_id>/<str:new_name>/",
        ProviderListApiCloneView.as_view(),
        name=ProviderApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:provider_id>/",
        ProviderListApiDeleteView.as_view(),
        name=ProviderApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:provider_id>/<str:new_name>/",
        ProviderListApiRenameView.as_view(),
        name=ProviderApiWebReverseNames.rename,
    ),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
]
