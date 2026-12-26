"""
The URLs of the web console's API key pages, mounted at ``/authtoken/``.

- ``/authtoken/`` is the list of API keys, where a user finds and manages theirs.
- ``/authtoken/<key id>/`` is the manifest of one key.
- ``/authtoken/email/api-key/<first_name>/`` previews the email that brings a student their API key. It exists only in
  the local environment, for the developers who work on the email.

The first two pages belong to the single-page console, so their views only return the console's ``index.html``. The
endpoints from which the console then gets its data are in :mod:`smarter.apps.core.drf.api.web.urls`.
"""

from django.urls import path

from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailview import AuthTokenDetailView
from .views.email import EmailApiKeyView
from .views.listview.view import AuthTokenListView


class AuthTokenReverseNames:
    """
    The names of the URL patterns of the API key pages.

    Code that needs the URL of a page passes one of the names to ``reverse()``, together with ``namespace``, instead of
    writing the path itself. Each name is the snake_case form of the name of the view's class. ``email_api_key`` exists
    only in the local environment.

    The endpoints that the list page calls have names of their own, in
    :class:`smarter.apps.core.drf.api.web.urls.AuthTokenApiWebReverseNames`.
    """

    namespace = namespace

    detailview = to_snake_case(AuthTokenDetailView.__name__)

    listview = to_snake_case(AuthTokenListView.__name__)

    email_api_key = to_snake_case(EmailApiKeyView.__name__)


app_name = namespace

urlpatterns = [
    path("", AuthTokenListView.as_view(), name=AuthTokenReverseNames.listview),
    path("<uuid:authtoken_id>/", AuthTokenDetailView.as_view(), name=AuthTokenReverseNames.detailview),
]

if smarter_settings.environment == SmarterEnvironments.LOCAL:
    urlpatterns += [
        path("email/api-key/<first_name>/", EmailApiKeyView.as_view(), name=AuthTokenReverseNames.email_api_key),
    ]
