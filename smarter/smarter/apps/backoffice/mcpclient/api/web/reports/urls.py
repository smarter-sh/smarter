"""
URL configuration for the usage reports of an MCPClient in the web console's api.

These are mounted at ``/api/web/mcpclient/reports/``. See :mod:`smarter.lib.reports.engine.views` for their query strings and answers.

- ``summary/``: the usage of every one of the MCPClients that the user may read.
- ``usage/<mcpclient_id>/``: the usage report of an MCPClient.
- ``history/<mcpclient_id>/``: a page of its requests, newest first.

These reports are read on demand; none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.mcpclient.api.web.reports.views import (
    MCPClientHistoryView,
    MCPClientSummaryView,
    MCPClientUsageView,
)
from smarter.apps.backoffice.mcpclient.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class MCPClientReportsApiWebReverseNames:
    """
    Reverse view names for the usage reports of an MCPClient in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{MCPClientReportsApiWebReverseNames.namespace}:{MCPClientReportsApiWebReverseNames.usage}",
            kwargs={"mcpclient_id": resource.pk},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    summary = to_snake_case(MCPClientSummaryView.__name__)
    usage = to_snake_case(MCPClientUsageView.__name__)
    history = to_snake_case(MCPClientHistoryView.__name__)


urlpatterns = [
    path("summary/", MCPClientSummaryView.as_view(), name=MCPClientReportsApiWebReverseNames.summary),
    path("usage/<int:mcpclient_id>/", MCPClientUsageView.as_view(), name=MCPClientReportsApiWebReverseNames.usage),
    path(
        "history/<int:mcpclient_id>/", MCPClientHistoryView.as_view(), name=MCPClientReportsApiWebReverseNames.history
    ),
]
