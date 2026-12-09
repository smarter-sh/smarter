"""
A Proxy's history: its requests, newest first, a page at a time, as the History tab of its detail shows them.

A Proxy may have forwarded many thousands of requests, so a page is found with a keyset, not an offset: the cursor
of a page is the time and id of its last request, and the next page is the requests before it, in the order of the
index on (proxy, created_at). Every page costs the same, however deep. The requests are the
:class:`~smarter.apps.proxy.models.ProxyRequestRecord` rows that the usage reports sum, and who sees which follows
the same :func:`~smarter.apps.proxy.reports.usage.usage_scope`.
"""

from datetime import datetime
from datetime import timezone as dt_timezone
from typing import Optional

from django.db.models import Q, QuerySet

from smarter.apps.account.models import UserProfile
from smarter.apps.proxy.api.web.reports.usage_contract import (
    ProxyHistoryEntry,
    ProxyHistoryPage,
    ProxyHistoryQuery,
)
from smarter.apps.proxy.models import Proxy, ProxyRequestRecord
from smarter.apps.proxy.reports.usage import (
    ERROR_STATUS,
    ProxyUsageQueryError,
    filter_by_api_key,
    filter_by_user,
    usage_scope,
    visible_records,
)

CURSOR_SEPARATOR = "_"
"""Separates the microseconds since the epoch and the id, in a cursor."""


def cursor_of(record: ProxyRequestRecord) -> str:
    """
    The cursor after a request: its time, in microseconds since the epoch, and its id.

    :param record: The last request of a page.
    :returns: The cursor, e.g. ``1796731200000000_4711``.
    """
    created_at: datetime = record.created_at  # type: ignore[assignment]
    microseconds = round(created_at.timestamp() * 1_000_000)
    return f"{microseconds}{CURSOR_SEPARATOR}{record.pk}"


def parse_cursor(cursor: str) -> tuple[datetime, int]:
    """
    The time and id of a cursor.

    :param cursor: A cursor of :func:`cursor_of`.
    :returns: The time, in UTC, and the id.
    :raises ProxyUsageQueryError: if it isn't a cursor.
    """
    microseconds, separator, record_id = cursor.partition(CURSOR_SEPARATOR)
    if not separator or not microseconds.isdigit() or not record_id.isdigit():
        raise ProxyUsageQueryError("before must be the nextCursor of a page.")
    created_at = datetime.fromtimestamp(int(microseconds) / 1_000_000, tz=dt_timezone.utc)
    return created_at, int(record_id)


def before(records: QuerySet[ProxyRequestRecord], cursor: Optional[str]) -> QuerySet[ProxyRequestRecord]:
    """
    The requests before a cursor, or all of them without one.

    :param records: The requests.
    :param cursor: The cursor, or None.
    :returns: The requests.
    :raises ProxyUsageQueryError: if the cursor is invalid.
    """
    if cursor is None:
        return records
    created_at, record_id = parse_cursor(cursor)
    earlier = Q(created_at__lt=created_at)
    same_time_lower_id = Q(created_at=created_at, id__lt=record_id)
    return records.filter(earlier | same_time_lower_id)


def entry_of(record: ProxyRequestRecord) -> ProxyHistoryEntry:
    """A request, as an entry of the history."""
    key_id: Optional[str] = None
    if record.key_id is not None:
        key_id = str(record.key_id)
    entry = ProxyHistoryEntry(
        id=record.pk,
        created_at=record.created_at,  # type: ignore[arg-type]
        user_profile_id=record.user_profile_id,  # type: ignore[attr-defined]
        username=record.username,
        key_id=key_id,
        key_name=record.key_name,
        method=record.method,
        path=record.path,
        status=record.status,
        model=record.model,
        prompt_tokens=record.prompt_tokens,
        completion_tokens=record.completion_tokens,
        total_tokens=record.total_tokens,
        cost=float(record.cost),
        elapsed_ms=record.elapsed_ms,
    )
    return entry


def build_history_page(proxy: Proxy, user_profile: UserProfile, query: ProxyHistoryQuery) -> ProxyHistoryPage:
    """
    A page of a Proxy's history, as a user may see it.

    :param proxy: The Proxy.
    :param user_profile: The user's profile.
    :param query: The page's cursor, size and filters.
    :returns: The page.
    :raises ProxyUsageQueryError: if the query can't be answered, e.g. an invalid cursor or API key.
    """
    scope = usage_scope(user_profile)
    records = visible_records(proxy, user_profile, scope)
    records = filter_by_user(records, query.user)
    records = filter_by_api_key(records, query.api_key)
    if query.errors_only:
        records = records.filter(status__gte=ERROR_STATUS)
    records = before(records, query.before)
    newest_first = records.order_by("-created_at", "-id")
    # one more than the page, to know whether there is a next page.
    rows = list(newest_first[: query.limit + 1])
    page_rows = rows[: query.limit]
    next_cursor: Optional[str] = None
    if len(rows) > query.limit:
        next_cursor = cursor_of(page_rows[-1])
    entries = [entry_of(record) for record in page_rows]
    page = ProxyHistoryPage(
        proxy_id=proxy.pk,
        proxy_name=proxy.name,
        scope=scope,
        entries=entries,
        next_cursor=next_cursor,
    )
    return page


__all__ = ["build_history_page", "cursor_of", "parse_cursor"]
