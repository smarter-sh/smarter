"""
The URLs of the Secret pages in the web console, where users look after their stored credentials.

- ``/secret/``: the list of the user's Secrets, with their owners and expiration dates.
- ``/secret/secrets/<hashed_id>/``: the manifest of one Secret, with a masked value.

Smarter mounts the URLs only if ``smarter_settings.app_secret_enable`` is true. The list loads its rows from the API
at ``/api/web/secret/``, whose URLs are in :mod:`smarter.apps.core.secret.api.web.urls`. Other code reverses the URLs
by the names in :class:`SecretReverseNames`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailview import SecretDetailView
from .views.listview.view import SecretListView


class SecretReverseNames:
    """
    The names of the URL patterns of the Secret pages.

    Code that needs the URL of a page passes one of the names to ``reverse()``, together with ``namespace``, instead
    of writing the path itself. For example, :attr:`Secret.manifest_url
    <smarter.apps.core.secret.models.Secret.manifest_url>` is built from ``detailview``.

    The names of the API's URLs are in :class:`~smarter.apps.core.secret.api.web.urls.SecretApiWebReverseNames`.
    """

    namespace = namespace

    detailview = to_snake_case(SecretDetailView.__name__)
    listview = to_snake_case(SecretListView.__name__)


app_name = namespace

urlpatterns = [
    path("", SecretListView.as_view(), name=SecretReverseNames.listview),
    path("secrets/<str:hashed_id>/", SecretDetailView.as_view(), name=SecretReverseNames.detailview),
]
