"""
The views of the usage reports of Vectorsearches, in the web console's api.

Each derives from a view of :mod:`smarter.apps.core.account.reports.engine.views`, which describes its query string and
response, and only sets the kind of resource.
"""

from smarter.apps.backoffice.vectorsearch.reports.usage import VECTORSEARCH_REPORTS
from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)


class VectorsearchSummaryView(ResourceSummaryViewBase):
    """Return the usage of every Vectorsearch that the user may read."""

    report_kind = VECTORSEARCH_REPORTS
    url_kwarg = "vectorsearch_id"


class VectorsearchUsageView(ResourceUsageViewBase):
    """Return the usage report of a Vectorsearch."""

    report_kind = VECTORSEARCH_REPORTS
    url_kwarg = "vectorsearch_id"


class VectorsearchHistoryView(ResourceHistoryViewBase):
    """Return a page of a Vectorsearch's requests, newest first."""

    report_kind = VECTORSEARCH_REPORTS
    url_kwarg = "vectorsearch_id"


__all__ = ["VectorsearchHistoryView", "VectorsearchSummaryView", "VectorsearchUsageView"]
