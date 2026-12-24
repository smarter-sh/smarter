"""
The views of the usage reports of a Vectorsearch, in the web console's api.

Each is a :mod:`smarter.apps.core.account.reports.engine.views` view, with its kind of resource: see that module for their query strings and answers.
"""

from smarter.apps.backoffice.vectorsearch.reports.usage import VECTORSEARCH_REPORTS
from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)


class VectorsearchSummaryView(ResourceSummaryViewBase):
    """The usage of every one of the Vectorsearches that the user may read."""

    report_kind = VECTORSEARCH_REPORTS
    url_kwarg = "vectorsearch_id"


class VectorsearchUsageView(ResourceUsageViewBase):
    """The usage report of a Vectorsearch."""

    report_kind = VECTORSEARCH_REPORTS
    url_kwarg = "vectorsearch_id"


class VectorsearchHistoryView(ResourceHistoryViewBase):
    """A page of the history of a Vectorsearch: its requests, newest first."""

    report_kind = VECTORSEARCH_REPORTS
    url_kwarg = "vectorsearch_id"


__all__ = ["VectorsearchHistoryView", "VectorsearchSummaryView", "VectorsearchUsageView"]
