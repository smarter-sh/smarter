"""
The views of the usage reports of the LLMClients in the web console's API.

Each view applies one of the generic views of :mod:`smarter.apps.core.account.reports.engine.views` to
:data:`~smarter.apps.frontoffice.llmclient.reports.usage.LLMCLIENT_REPORTS`. That module documents their query strings
and responses.
"""

from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)
from smarter.apps.frontoffice.llmclient.reports.usage import LLMCLIENT_REPORTS


class LLMClientSummaryView(ResourceSummaryViewBase):
    """Return the usage of each LLMClient that the user may read."""

    report_kind = LLMCLIENT_REPORTS
    url_kwarg = "llmclient_id"


class LLMClientUsageView(ResourceUsageViewBase):
    """Return the usage report of one LLMClient."""

    report_kind = LLMCLIENT_REPORTS
    url_kwarg = "llmclient_id"


class LLMClientHistoryView(ResourceHistoryViewBase):
    """Return a page of the requests of one LLMClient, newest first."""

    report_kind = LLMCLIENT_REPORTS
    url_kwarg = "llmclient_id"


__all__ = ["LLMClientHistoryView", "LLMClientSummaryView", "LLMClientUsageView"]
