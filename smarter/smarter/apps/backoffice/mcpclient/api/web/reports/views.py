"""
The views of the usage reports of an MCPClient, in the web console's api.

Each is a :mod:`smarter.apps.core.account.reports.engine.views` view, with its kind of resource: see that module for their query strings and answers.
"""

from smarter.apps.backoffice.mcpclient.reports.usage import MCPCLIENT_REPORTS
from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)


class MCPClientSummaryView(ResourceSummaryViewBase):
    """The usage of every one of the MCPClients that the user may read."""

    report_kind = MCPCLIENT_REPORTS
    url_kwarg = "mcpclient_id"


class MCPClientUsageView(ResourceUsageViewBase):
    """The usage report of an MCPClient."""

    report_kind = MCPCLIENT_REPORTS
    url_kwarg = "mcpclient_id"


class MCPClientHistoryView(ResourceHistoryViewBase):
    """A page of the history of an MCPClient: its requests, newest first."""

    report_kind = MCPCLIENT_REPORTS
    url_kwarg = "mcpclient_id"


__all__ = ["MCPClientHistoryView", "MCPClientSummaryView", "MCPClientUsageView"]
