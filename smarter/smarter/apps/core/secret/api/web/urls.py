"""
The URLs of the web console's API for Secrets.

The console's Secret list gets its rows from these URLs, and calls them when the user clones, renames or deletes a
Secret from a row's menu. They are mounted at ``/api/web/secret/``, unless the setting ``app_secret_enable`` is false:

- ``listview/``, optionally followed by ``owned/``, ``shared/`` or ``all/``: a page of the Secret list.
- ``clone/<secret_id>/<new_name>/``, ``rename/<secret_id>/<new_name>/`` and ``delete/<secret_id>/``: the actions of a
  row, which are ``POST`` requests.

None of them returns or accepts the value of a Secret.

The views are in :mod:`smarter.apps.core.secret.views.listview.api`. The console calls them with the browser's Django
session and CSRF token. See :mod:`smarter.apps.backoffice.api.web`, and
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path, re_path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.core.secret.const import namespace
from smarter.apps.core.secret.views.listview.api import (
    SecretListApiCloneView,
    SecretListApiDeleteView,
    SecretListApiRenameView,
    SecretListApiView,
)
from smarter.common.utils import to_snake_case

app_name = namespace


class SecretApiWebReverseNames:
    """
    The names of the URL patterns of the web console's API for Secrets.

    Code that needs the URL of an endpoint, such as a test, passes one of the names to
    :func:`~smarter.lib.django.shortcuts.reverse`, together with ``namespace``, instead of writing the path itself.
    The path can then change without breaking that code.

    ``listview_all`` is the URL without an ownership filter, and ``listview`` the one that accepts it. ``clone``,
    ``delete`` and ``rename`` are the actions of a row.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(SecretApiWebReverseNames.namespace, SecretApiWebReverseNames.listview_all)
        # "/api/web/secret/listview/"
    """

    namespace = f"{path_namespace}:{namespace}"

    listview = to_snake_case(SecretListApiView.__name__)
    listview_all = to_snake_case(SecretListApiView.__name__) + "_all"
    clone = to_snake_case(SecretListApiCloneView.__name__)
    delete = to_snake_case(SecretListApiDeleteView.__name__)
    rename = to_snake_case(SecretListApiRenameView.__name__)


urlpatterns = [
    path("listview/", SecretListApiView.as_view(), name=SecretApiWebReverseNames.listview_all),
    re_path(
        r"^listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        SecretListApiView.as_view(),
        name=SecretApiWebReverseNames.listview,
    ),
    path(
        "clone/<int:secret_id>/<str:new_name>/",
        SecretListApiCloneView.as_view(),
        name=SecretApiWebReverseNames.clone,
    ),
    path(
        "delete/<int:secret_id>/",
        SecretListApiDeleteView.as_view(),
        name=SecretApiWebReverseNames.delete,
    ),
    path(
        "rename/<int:secret_id>/<str:new_name>/",
        SecretListApiRenameView.as_view(),
        name=SecretApiWebReverseNames.rename,
    ),
]
