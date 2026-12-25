"""
URL configuration of the web console's API key (AuthToken) pages.

The endpoints that the list page's React app calls are in the web console's api: see
:mod:`smarter.apps.core.drf.api.web.urls`.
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
    Holds the names of the API key url patterns, for ``reverse()``.

    Each name is ``to_snake_case()`` of its view class's name. The endpoints that the list page's
    React app calls are in :class:`smarter.apps.core.drf.api.web.urls.AuthTokenApiWebReverseNames`.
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
