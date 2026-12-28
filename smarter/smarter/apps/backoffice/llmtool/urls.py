"""
URL configuration of the llmtool app's pages in the web console.

They are the list of plugins, a plugin's manifest, the Approvals page, and the OAuth sign in of a cloud drive. The apis
that the pages call are in :mod:`smarter.apps.backoffice.llmtool.api.web.urls`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.approvals import ToolCallApprovalsView
from .views.detailview import PluginDetailView
from .views.drive_oauth import DriveOAuthAuthorizeView, DriveOAuthCallbackView
from .views.listview.view import PluginListView

app_name = namespace


class PluginReverseNames:
    """
    Reverse view names for the plugin app's console pages.

    The endpoints that the list page's React app calls are in the web console's api:
    see :class:`smarter.apps.backoffice.llmtool.api.web.urls.PluginApiWebReverseNames`.
    """

    namespace = namespace

    listview = to_snake_case(PluginListView.__name__)
    detailview = to_snake_case(PluginDetailView.__name__)
    drive_oauth_authorize = to_snake_case(DriveOAuthAuthorizeView.__name__)
    drive_oauth_callback = to_snake_case(DriveOAuthCallbackView.__name__)
    approvals = to_snake_case(ToolCallApprovalsView.__name__)


urlpatterns = [
    path("", PluginListView.as_view(), name=PluginReverseNames.listview),
    path("plugins/<str:hashed_id>/", PluginDetailView.as_view(), name=PluginReverseNames.detailview),
    path(
        "plugins/<str:hashed_id>/authorize/",
        DriveOAuthAuthorizeView.as_view(),
        name=PluginReverseNames.drive_oauth_authorize,
    ),
    path("oauth/callback/", DriveOAuthCallbackView.as_view(), name=PluginReverseNames.drive_oauth_callback),
    path("approvals/", ToolCallApprovalsView.as_view(), name=PluginReverseNames.approvals),
]
