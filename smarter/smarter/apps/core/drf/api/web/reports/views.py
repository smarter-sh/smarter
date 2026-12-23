"""
The views of the usage reports of a Smarter API key, in the web console's api.

Each is a :mod:`smarter.apps.core.account.reports.engine.views` view, with its kind of resource: see that module for their query strings and answers.
"""

from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)
from smarter.apps.core.drf.reports.usage import API_KEY_REPORTS


class ApiKeySummaryView(ResourceSummaryViewBase):
    """The usage of every one of the Smarter API keys that the user may read."""

    report_kind = API_KEY_REPORTS
    url_kwarg = "key_id"


class ApiKeyUsageView(ResourceUsageViewBase):
    """The usage report of a Smarter API key."""

    report_kind = API_KEY_REPORTS
    url_kwarg = "key_id"


class ApiKeyHistoryView(ResourceHistoryViewBase):
    """A page of the history of a Smarter API key: its requests, newest first."""

    report_kind = API_KEY_REPORTS
    url_kwarg = "key_id"


__all__ = ["ApiKeyHistoryView", "ApiKeySummaryView", "ApiKeyUsageView"]
