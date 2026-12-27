"""
The views of the usage reports of API keys, in the web console's API.

A user who has given keys to several programs wants to compare them, to look at one of them more closely, and finally to
see its individual requests. Each step is a view: :class:`ApiKeySummaryView`, :class:`ApiKeyUsageView` and
:class:`ApiKeyHistoryView`.

The views contain almost no code, because :mod:`smarter.apps.core.account.reports.engine.views` implements them for
every kind of resource: the validation of the query, the permission check and the response. Each class here states only
which kind it reports on, :data:`~smarter.apps.core.drf.reports.usage.API_KEY_REPORTS`, and that the URL identifies a
key by its ``key_id``.
"""

from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)
from smarter.apps.core.drf.reports.usage import API_KEY_REPORTS


class ApiKeySummaryView(ResourceSummaryViewBase):
    """
    Returns the usage of every API key that the user may read: ``GET /api/web/authtoken/reports/summary/``.

    The user must be signed in. The query parameters ``granularity``, ``start`` and ``end`` select the period, and a
    query that is not valid is answered with ``400``. The web console uses the summary to compare keys, and to find
    those that nobody uses any more.
    """

    report_kind = API_KEY_REPORTS
    url_kwarg = "key_id"


class ApiKeyUsageView(ResourceUsageViewBase):
    """
    Returns the usage report of one API key: ``GET /api/web/authtoken/reports/usage/<key_id>/``.

    The report breaks down the requests that the key authenticated, and the LLM calls that they made: see
    :mod:`smarter.apps.core.drf.reports.usage`. The response is ``404`` if the user may not read the key, and ``400`` if
    the query is not valid.
    """

    report_kind = API_KEY_REPORTS
    url_kwarg = "key_id"


class ApiKeyHistoryView(ResourceHistoryViewBase):
    """
    Returns a page of the requests that one API key authenticated: ``GET /api/web/authtoken/reports/history/<key_id>/``.

    The newest requests come first. To get the next page, the client passes the ``nextCursor`` of the current page as
    ``before``. The response is ``404`` if the user may not read the key, and ``400`` if the query is not valid.
    """

    report_kind = API_KEY_REPORTS
    url_kwarg = "key_id"


__all__ = ["ApiKeyHistoryView", "ApiKeySummaryView", "ApiKeyUsageView"]
