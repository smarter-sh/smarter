"""
The URLs of the web console's API for API keys, mounted at ``/api/web/authtoken/``.

The console's pages for API keys call these endpoints. The URLs of the pages themselves are in
:mod:`smarter.apps.core.drf.urls`.

- ``listview/``, ``clone/``, ``rename/`` and ``delete/`` serve the list page, with the actions on its rows. Their views
  are in :mod:`smarter.apps.core.drf.views.listview.api`.
- ``keys/`` is the API key manager, which a Proxy's API Keys tab uses too: :mod:`smarter.apps.core.drf.api.web.keys`.
- ``reports/`` has the usage reports: :mod:`smarter.apps.core.drf.api.web.reports.urls`.

A URL identifies a key by its public ``key_id``, a UUID. It never contains the key's primary key, which is the digest of
its token.

These endpoints are part of Smarter's Django-React integration: the console calls them with the browser's Django session
and CSRF token. See :mod:`smarter.apps.backoffice.api.web` and
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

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

from .keys import (
    ApiKeyManagerBudgetView,
    ApiKeyManagerKeyView,
    ApiKeyManagerView,
)
from .reports import urls as reports_web_urls

app_name = namespace


class AuthTokenApiWebReverseNames:
    """
    The names of the URL patterns of the web console's API for API keys.

    Code that needs the URL of an endpoint passes one of the names to ``reverse()``, together with ``namespace``,
    instead of writing the path itself:

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(AuthTokenApiWebReverseNames.namespace, AuthTokenApiWebReverseNames.listview_all)

    Most names are derived from the name of the view's class. ``listview_all`` is the list without an ownership filter
    in its path, and ``listview`` is the list with one.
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
