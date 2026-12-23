"""
The views of the usage reports of an LLMClient, in the web console's api.

Each is a :mod:`smarter.apps.core.account.reports.engine.views` view, with its kind of resource: see that module for their query strings and answers.
"""

from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)
from smarter.apps.frontoffice.llmclient.reports.usage import LLMCLIENT_REPORTS


class LLMClientSummaryView(ResourceSummaryViewBase):
    """The usage of every one of the LLMClients that the user may read."""

    report_kind = LLMCLIENT_REPORTS
    url_kwarg = "llmclient_id"


class LLMClientUsageView(ResourceUsageViewBase):
    """The usage report of an LLMClient."""

    report_kind = LLMCLIENT_REPORTS
    url_kwarg = "llmclient_id"


class LLMClientHistoryView(ResourceHistoryViewBase):
    """A page of the history of an LLMClient: its requests, newest first."""

    report_kind = LLMCLIENT_REPORTS
    url_kwarg = "llmclient_id"


__all__ = ["LLMClientHistoryView", "LLMClientSummaryView", "LLMClientUsageView"]
