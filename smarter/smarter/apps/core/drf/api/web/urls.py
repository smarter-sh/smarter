"""
URL configuration for the API key (AuthToken) endpoints in the web console's api.

These are mounted at ``/api/web/authtoken/``, and the API key list page's React app calls
them. See :mod:`smarter.apps.backoffice.api.web` and :mod:`smarter.apps.core.drf.views.listview.api`. The API key
manager, ``keys/``, which a Proxy's API Keys tab calls, is :mod:`smarter.apps.core.drf.api.web.keys`.
An API key's usage reports are under ``reports/``: :mod:`smarter.apps.core.drf.api.web.reports.urls`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

from smarter.apps.core.drf.api.web.keys import (
    ApiKeyManagerBudgetView,
    ApiKeyManagerKeyView,
    ApiKeyManagerView,
)
from smarter.apps.core.drf.api.web.reports import urls as reports_web_urls
from smarter.apps.core.drf.const import namespace
from smarter.apps.core.drf.views.listview.api import (
    AuthTokenListApiCloneView,
    AuthTokenListApiDeleteView,
    AuthTokenListApiRenameView,
    AuthTokenListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

app_name = namespace


class AuthTokenApiWebReverseNames:
    """
    Reverse view names for the API key (AuthToken) endpoints in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(AuthTokenApiWebReverseNames.namespace, AuthTokenApiWebReverseNames.listview_all)
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(AuthTokenListApiView.__name__)
    listview_all = to_snake_case(AuthTokenListApiView.__name__) + "_all"
    clone = to_snake_case(AuthTokenListApiCloneView.__name__)
    delete = to_snake_case(AuthTokenListApiDeleteView.__name__)
    rename = to_snake_case(AuthTokenListApiRenameView.__name__)
    keys = to_snake_case(ApiKeyManagerView.__name__)
    key = to_snake_case(ApiKeyManagerKeyView.__name__)
    key_budget = to_snake_case(ApiKeyManagerBudgetView.__name__)


urlpatterns = [
    path("listview/", AuthTokenListApiView.as_view(), name=AuthTokenApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        AuthTokenListApiView.as_view(),
        name=AuthTokenApiWebReverseNames.listview,
    ),
    path(
        "clone/<uuid:authtoken_id>/<str:new_name>/",
        AuthTokenListApiCloneView.as_view(),
        name=AuthTokenApiWebReverseNames.clone,
    ),
    path(
        "delete/<uuid:authtoken_id>/",
        AuthTokenListApiDeleteView.as_view(),
        name=AuthTokenApiWebReverseNames.delete,
    ),
    path(
        "rename/<uuid:authtoken_id>/<str:new_name>/",
        AuthTokenListApiRenameView.as_view(),
        name=AuthTokenApiWebReverseNames.rename,
    ),
    path("keys/", ApiKeyManagerView.as_view(), name=AuthTokenApiWebReverseNames.keys),
    path("keys/<uuid:key_id>/", ApiKeyManagerKeyView.as_view(), name=AuthTokenApiWebReverseNames.key),
    path(
        "keys/<uuid:key_id>/budgets/<int:budget_id>/",
        ApiKeyManagerBudgetView.as_view(),
        name=AuthTokenApiWebReverseNames.key_budget,
    ),
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
]
