"""
The URLs of the web console's API for custom domains.

The console's Custom Domain list is a React application. It gets its rows from these URLs, and calls them when the
user clones, renames or deletes a domain from a row's menu. They are mounted at ``/api/web/customdomain/``, unless the
setting ``app_customdomain_enable`` is false:

- ``listview/``, optionally followed by ``owned/``, ``shared/`` or ``all/``: a page of the Custom Domain list.
- ``clone/<custom_domain_id>/<new_name>/``, ``rename/<custom_domain_id>/<new_name>/`` and
  ``delete/<custom_domain_id>/``: the actions of a row, which are ``POST`` requests.
- ``reports/``: the usage reports, whose URLs are in :mod:`smarter.apps.core.customdomain.api.web.reports.urls`.

The API has no URL that creates, registers or verifies a domain. Those are commands of the ``smarter`` CLI, such as
``smarter apply`` and ``smarter deploy``.

The views are in :mod:`smarter.apps.core.customdomain.views.listview.api`. The console calls them with the browser's
Django session and CSRF token. See :mod:`smarter.apps.backoffice.api.web`, and
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path, re_path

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

from .reports import urls as reports_web_urls

app_name = namespace


class CustomDomainApiWebReverseNames:
    """
    The names of the URL patterns of the web console's API for custom domains.

    Code that needs the URL of an endpoint passes one of the names to :func:`~smarter.lib.django.shortcuts.reverse`,
    together with ``namespace``, instead of writing the path itself. ``listview_all`` is the URL without an ownership
    filter, and ``listview`` the one that accepts it.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(CustomDomainApiWebReverseNames.namespace, CustomDomainApiWebReverseNames.listview_all)
        # "/api/web/customdomain/listview/"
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
