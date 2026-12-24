"""
The views of the usage reports of a Vectorstore, in the web console's api.

Each is a :mod:`smarter.apps.core.account.reports.engine.views` view, with its kind of resource: see that module for their query strings and answers.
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
