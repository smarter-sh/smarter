"""
URL configuration for the CustomDomain app's endpoints in the web console's api.

These are mounted at ``/api/web/customdomain/``, and the Custom Domain list page's React app calls
them. See :mod:`smarter.apps.backoffice.api.web` and :mod:`smarter.apps.core.customdomain.views.listview.api`.
A CustomDomain's usage reports are under ``reports/``: :mod:`smarter.apps.core.customdomain.api.web.reports.urls`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.core.customdomain.api.web.reports import urls as reports_web_urls
from smarter.apps.core.customdomain.const import namespace
from smarter.apps.core.customdomain.views.listview.api import (
    CustomDomainListApiCloneView,
    CustomDomainListApiDeleteView,
    CustomDomainListApiRenameView,
    CustomDomainListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

app_name = namespace


class CustomDomainApiWebReverseNames:
    """
    Reverse view names for the CustomDomain app's endpoints in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(CustomDomainApiWebReverseNames.namespace, CustomDomainApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(CustomDomainListApiView.__name__)
    listview_all = to_snake_case(CustomDomainListApiView.__name__) + "_all"
    clone = to_snake_case(CustomDomainListApiCloneView.__name__)
    delete = to_snake_case(CustomDomainListApiDeleteView.__name__)
    rename = to_snake_case(CustomDomainListApiRenameView.__name__)


urlpatterns = [
    path("listview/", CustomDomainListApiView.as_view(), name=CustomDomainApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        CustomDomainListApiView.as_view(),
        name=CustomDomainApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:custom_domain_id>/<str:new_name>/",
        CustomDomainListApiCloneView.as_view(),
        name=CustomDomainApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:custom_domain_id>/",
        CustomDomainListApiDeleteView.as_view(),
        name=CustomDomainApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:custom_domain_id>/<str:new_name>/",
        CustomDomainListApiRenameView.as_view(),
        name=CustomDomainApiWebReverseNames.rename,
    ),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
]
