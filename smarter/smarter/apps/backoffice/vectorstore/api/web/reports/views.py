"""
The views of the usage reports of a Vectorstore, in the web console's API.

Each is a view of :mod:`smarter.apps.core.account.reports.engine.views`, which describes its query string and answer,
with the definition of the Vectorstore reports,
:data:`~smarter.apps.backoffice.vectorstore.reports.usage.VECTORSTORE_REPORTS`.
"""

from smarter.apps.backoffice.vectorstore.reports.usage import VECTORSTORE_REPORTS
from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)


class VectorstoreSummaryView(ResourceSummaryViewBase):
    """The usage of every one of the Vectorstores that the user may read."""

    report_kind = VECTORSTORE_REPORTS
    url_kwarg = "vectorstore_id"


class VectorstoreUsageView(ResourceUsageViewBase):
    """The usage report of a Vectorstore."""

    report_kind = VECTORSTORE_REPORTS
    url_kwarg = "vectorstore_id"


class VectorstoreHistoryView(ResourceHistoryViewBase):
    """A page of the history of a Vectorstore: its requests, newest first."""

    report_kind = VECTORSTORE_REPORTS
    url_kwarg = "vectorstore_id"


__all__ = ["VectorstoreHistoryView", "VectorstoreSummaryView", "VectorstoreUsageView"]
