"""
The urls of the MCPClient REST api, mounted at ``/api/v1/mcpclients/``.

Every view of one MCPClient has two urls, one with the MCPClient's hashed id and one with its id. What each view does is
in :mod:`smarter.apps.backoffice.mcpclient.api.v1.views.views`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.views import (
    MCPClientListView,
    MCPClientPinDecisionView,
    MCPClientPinsView,
    MCPClientRefreshView,
    MCPClientToolCallView,
    MCPClientToolsView,
    MCPClientView,
)

app_name = namespace
BY_ID = "_by_id"
"""The end of the name of a url that has the MCPClient's id."""

BY_HASHED_ID = "_by_hashed_id"
"""The end of the name of a url that has the MCPClient's hashed id."""


class MCPClientApiV1ReverseViews:
    """
    The url names of the MCPClient api, for ``reverse()``.

    Each view of one MCPClient has a name that ends in :data:`BY_HASHED_ID`, and one that ends in :data:`BY_ID`.

    .. code-block:: python

        from django.urls import reverse

        url = reverse(
            f"{MCPClientApiV1ReverseViews.namespace}:{MCPClientApiV1ReverseViews.tools_by_hashed_id}",
            kwargs={"hashed_id": mcpclient.hashed_id},
        )
    """

    namespace = "api:v1:mcpclient"

    list_view = to_snake_case(MCPClientListView.__name__)

    mcpclient_by_hashed_id = to_snake_case(MCPClientView.__name__) + BY_HASHED_ID
    tools_by_hashed_id = to_snake_case(MCPClientToolsView.__name__) + BY_HASHED_ID
    refresh_by_hashed_id = to_snake_case(MCPClientRefreshView.__name__) + BY_HASHED_ID
    tool_call_by_hashed_id = to_snake_case(MCPClientToolCallView.__name__) + BY_HASHED_ID
    pins_by_hashed_id = to_snake_case(MCPClientPinsView.__name__) + BY_HASHED_ID
    pin_decision_by_hashed_id = to_snake_case(MCPClientPinDecisionView.__name__) + BY_HASHED_ID

    mcpclient_by_id = to_snake_case(MCPClientView.__name__) + BY_ID
    tools_by_id = to_snake_case(MCPClientToolsView.__name__) + BY_ID
    refresh_by_id = to_snake_case(MCPClientRefreshView.__name__) + BY_ID
    tool_call_by_id = to_snake_case(MCPClientToolCallView.__name__) + BY_ID
    pins_by_id = to_snake_case(MCPClientPinsView.__name__) + BY_ID
    pin_decision_by_id = to_snake_case(MCPClientPinDecisionView.__name__) + BY_ID


urlpatterns = [
    path("", MCPClientListView.as_view(), name=MCPClientApiV1ReverseViews.list_view),
    # by mcpclient_id
    path("<int:mcpclient_id>/", MCPClientView.as_view(), name=MCPClientApiV1ReverseViews.mcpclient_by_id),
    path("<int:mcpclient_id>/tools/", MCPClientToolsView.as_view(), name=MCPClientApiV1ReverseViews.tools_by_id),
    path("<int:mcpclient_id>/refresh/", MCPClientRefreshView.as_view(), name=MCPClientApiV1ReverseViews.refresh_by_id),
    path(
        "<int:mcpclient_id>/tools/<str:tool_name>/",
        MCPClientToolCallView.as_view(),
        name=MCPClientApiV1ReverseViews.tool_call_by_id,
    ),
    path("<int:mcpclient_id>/pins/", MCPClientPinsView.as_view(), name=MCPClientApiV1ReverseViews.pins_by_id),
    path(
        "<int:mcpclient_id>/pins/<int:pin_id>/<str:decision>/",
        MCPClientPinDecisionView.as_view(),
        name=MCPClientApiV1ReverseViews.pin_decision_by_id,
    ),
    # by hashed_id
    path("<str:hashed_id>/", MCPClientView.as_view(), name=MCPClientApiV1ReverseViews.mcpclient_by_hashed_id),
    path("<str:hashed_id>/tools/", MCPClientToolsView.as_view(), name=MCPClientApiV1ReverseViews.tools_by_hashed_id),
    path(
        "<str:hashed_id>/refresh/",
        MCPClientRefreshView.as_view(),
        name=MCPClientApiV1ReverseViews.refresh_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/tools/<str:tool_name>/",
        MCPClientToolCallView.as_view(),
        name=MCPClientApiV1ReverseViews.tool_call_by_hashed_id,
    ),
    path("<str:hashed_id>/pins/", MCPClientPinsView.as_view(), name=MCPClientApiV1ReverseViews.pins_by_hashed_id),
    path(
        "<str:hashed_id>/pins/<int:pin_id>/<str:decision>/",
        MCPClientPinDecisionView.as_view(),
        name=MCPClientApiV1ReverseViews.pin_decision_by_hashed_id,
    ),
]
