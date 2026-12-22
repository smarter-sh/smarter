"""
Django URL patterns for the mcpclient app's web console pages.

- ``/mcpclient/``
- ``/mcpclient/mcpclients/<hashed_id>/``
- ``/mcpclient/mcpclients/<hashed_id>/authorize/`` and ``/mcpclient/oauth/callback/``: an oauth2 MCPClient's
  authorization (:mod:`smarter.apps.backoffice.mcpclient.views.oauth`)

The MCPClient api is at ``/api/v1/mcpclients/`` (:mod:`smarter.apps.backoffice.mcpclient.api.v1.urls`), and the
endpoints that the console's React apps call are at ``/api/web/mcpclient/``
(:mod:`smarter.apps.backoffice.mcpclient.api.web.urls`).
"""

from django.urls import path

from smarter.apps.backoffice.mcpclient.views.detailview import MCPClientDetailView
from smarter.apps.backoffice.mcpclient.views.listview.view import MCPClientListView
from smarter.apps.backoffice.mcpclient.views.oauth import (
    MCPClientOAuthAuthorizeView,
    MCPClientOAuthCallbackView,
)
from smarter.common.utils import to_snake_case

from .const import namespace

app_name = namespace


class MCPClientReverseNames:
    """
    Reverse view names for the MCPClient app's console pages.

    The endpoints that the list page's React app calls are in the web console's api:
    see :class:`smarter.apps.backoffice.mcpclient.api.web.urls.MCPClientApiWebReverseNames`.
    """

    namespace = namespace

    detailview = to_snake_case(MCPClientDetailView.__name__)
    listview = to_snake_case(MCPClientListView.__name__)
    oauth_authorize = to_snake_case(MCPClientOAuthAuthorizeView.__name__)
    oauth_callback = to_snake_case(MCPClientOAuthCallbackView.__name__)


urlpatterns = [
    path("mcpclients/<str:hashed_id>/", MCPClientDetailView.as_view(), name=MCPClientReverseNames.detailview),
    path(
        "mcpclients/<str:hashed_id>/authorize/",
        MCPClientOAuthAuthorizeView.as_view(),
        name=MCPClientReverseNames.oauth_authorize,
    ),
    path("oauth/callback/", MCPClientOAuthCallbackView.as_view(), name=MCPClientReverseNames.oauth_callback),
    path("", MCPClientListView.as_view(), name=MCPClientReverseNames.listview),
]
