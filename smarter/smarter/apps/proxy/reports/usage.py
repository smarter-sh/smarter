"""
A Proxy's usage reports: its requests, tokens and cost, per day, week, month or year, from its.

:class:`~smarter.apps.proxy.models.ProxyRequestRecord` rows.

One report answers each of the Usage tab's questions:

- the trend over time, and its detail, one row per period: :attr:`ProxyUsageReport.periods`;
- the same for one user, or one Smarter API key: the ``user`` and ``api_key`` filters;
- which users, and which keys, used the Proxy, and how much: :attr:`ProxyUsageReport.users` and
  :attr:`ProxyUsageReport.api_keys`.

A user sees the requests of their own account only, unless they are a superuser, and only their own requests,
unless they administer the account (:func:`usage_scope`). Built-in Proxies are shared with every account, so no
account ever sees another account's users.

Periods are in UTC, the platform's time zone. A week starts on Monday.
"""

import uuid
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from typing import Any, Optional

from django.db.models import Count, Q, QuerySet, Sum
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek, TruncYear
from django.utils import timezone

from smarter.apps.account.models import UserProfile, user_administers_account
from smarter.apps.proxy.api.web.reports.usage_contract import (
    NO_API_KEY,
    Granularity,
    ProxyUsageAccount,
    ProxyUsageApiKey,
    ProxyUsageLlmModel,
    ProxyUsagePath,
    ProxyUsagePeriod,
    ProxyUsageQuery,
    ProxyUsageReport,
    ProxyUsageStatus,
    ProxyUsageTotals,
    ProxyUsageUser,
    UsageScope,
)
from smarter.apps.proxy.models import Proxy, ProxyRequestRecord
from smarter.lib.typing import SmarterDictType

DEFAULT_PERIODS: dict[str, int] = {"day": 30, "week": 12, "month": 12, "year": 5}
"""How many periods a report covers when it names no start."""

MAX_PERIODS = 400
"""The most periods that one report may have, e.g. a little more than a year of days."""

ERROR_STATUS = 400
"""The lowest HTTP status that counts as an error."""

TRUNCATE = {"day": TruncDay, "week": TruncWeek, "month": TruncMonth, "year": TruncYear}
"""The database function that truncates a time to the start of its period."""


class ProxyUsageQueryError(ValueError):
    """A report that can't be made, e.g. a range that ends before it starts.

    Its message says why.
    """


def period_start(granularity: Granularity, day: date) -> date:
    """
    The first day of the period that contains a day.

    :param granularity: The length of the periods.
    :param day: The day.
    :returns: The day itself, the Monday of its week, the first of its month, or the first of its year.
    """
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    if granularity == "month":
        return day.replace(day=1)
    if granularity == "year":
        return day.replace(month=1, day=1)
    return day


def next_period_start(granularity: Granularity, start: date) -> date:
    """
    The first day of the period after the one that starts on a day.

    :param granularity: The length of the periods.
    :param start: The first day of a period.
    :returns: The first day of the next period.
    """
    if granularity == "week":
        return start + timedelta(days=7)
    if granularity == "month":
        if start.month == 12:
            return date(start.year + 1, 1, 1)
        return date(start.year, start.month + 1, 1)
    if granularity == "year":
        return date(start.year + 1, 1, 1)
    return start + timedelta(days=1)


def previous_period_start(granularity: Granularity, start: date) -> date:
    """
    The first day of the period before the one that starts on a day.

    :param granularity: The length of the periods.
    :param start: The first day of a period.
    :returns: The first day of the previous period.
    """
    if granularity == "week":
        return start - timedelta(days=7)
    if granularity == "month":
        if start.month == 1:
            return date(start.year - 1, 12, 1)
        return date(start.year, start.month - 1, 1)
    if granularity == "year":
        return date(start.year - 1, 1, 1)
    return start - timedelta(days=1)


def period_starts(granularity: Granularity, start: date, end: date) -> list[date]:
    """
    The first day of each period that a range touches, oldest first.

    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The periods' first days.
    :raises ProxyUsageQueryError: if the range has more than :data:`MAX_PERIODS` periods.
    """
    retval: list[date] = []
    current = period_start(granularity, start)
    while current <= end:
        retval.append(current)
        if len(retval) > MAX_PERIODS:
            raise ProxyUsageQueryError(
                f"The range has more than {MAX_PERIODS} periods. Choose a shorter range, or longer periods."
            )
        current = next_period_start(granularity, current)
    return retval


def report_range(query: ProxyUsageQuery, today: date) -> tuple[date, date]:
    """
    The range of days that a report covers: the query's, else the last :data:`DEFAULT_PERIODS` periods to today.

    :param query: The report's query.
    :param today: Today, in UTC.
    :returns: The range's first and last days.
    :raises ProxyUsageQueryError: if the range ends before it starts.
    """
    end = query.end or today
    start = query.start
    if start is None:
        start = period_start(query.granularity, end)
        for _ in range(DEFAULT_PERIODS[query.granularity] - 1):
            start = previous_period_start(query.granularity, start)
    if end < start:
        raise ProxyUsageQueryError("The range ends before it starts.")
    return start, end


def usage_scope(user_profile: UserProfile) -> UsageScope:
    """
    Whose requests a user may see in a Proxy's usage reports.

    :param user_profile: The user's profile in the account that they are signed in to.
    :returns: ``all`` for a superuser, ``account`` for an account administrator, else ``own``.
    """
    user = user_profile.user
    if user.is_superuser:
        return "all"
    if user_administers_account(user, user_profile):
        return "account"
    return "own"


def visible_records(proxy: Proxy, user_profile: UserProfile, scope: UsageScope) -> QuerySet[ProxyRequestRecord]:
    """
    The Proxy's records that a user may see.

    :param proxy: The Proxy.
    :param user_profile: The user's profile.
    :param scope: The user's :func:`usage_scope`.
    :returns: The records.
    """
    records = ProxyRequestRecord.objects.filter(proxy=proxy)
    if scope == "account":
        records = records.filter(account_id=user_profile.account_id)  # type: ignore[attr-defined]
    if scope == "own":
        records = records.filter(user_profile=user_profile)
    return records


def filter_by_api_key(records: QuerySet[ProxyRequestRecord], api_key: Optional[str]) -> QuerySet[ProxyRequestRecord]:
    """
    Only the records of one Smarter API key, or of no key.

    :param records: The records.
    :param api_key: A key id, :data:`~smarter.apps.proxy.api.web.reports.usage_contract.NO_API_KEY`, or None for every record.
    :returns: The records.
    :raises ProxyUsageQueryError: if the key id is not a UUID.
    """
    if api_key is None:
        return records
    if api_key == NO_API_KEY:
        return records.filter(key_id__isnull=True)
    try:
        key_id = uuid.UUID(api_key)
    except ValueError as e:
        raise ProxyUsageQueryError(f"apiKey must be a key id, or '{NO_API_KEY}'.") from e
    return records.filter(key_id=key_id)


def filter_by_user(records: QuerySet[ProxyRequestRecord], user: Optional[int]) -> QuerySet[ProxyRequestRecord]:
    """
    Only the records of one user.

    :param records: The records.
    :param user: A user's profile id, or None for every record.
    :returns: The records.
    """
    if user is None:
        return records
    return records.filter(user_profile_id=user)


def sums() -> SmarterDictType:
    """The aggregates of :class:`~smarter.apps.proxy.api.web.reports.usage_contract.ProxyUsageTotals`."""
    retval: SmarterDictType = {
        "requests": Count("id"),
        "errors": Count("id", filter=Q(status__gte=ERROR_STATUS)),
        "prompt_tokens": Sum("prompt_tokens"),
        "completion_tokens": Sum("completion_tokens"),
        "total_tokens": Sum("total_tokens"),
        "cost": Sum("cost"),
    }
    return retval


def totals_of(row: Mapping[str, Any]) -> SmarterDictType:
    """
    The totals of an aggregate row, with zero for a sum of no rows.

    :param row: A row of :func:`sums`.
    :returns: The fields of :class:`~smarter.apps.proxy.api.web.reports.usage_contract.ProxyUsageTotals`.
    """
    cost = row.get("cost") or 0
    retval: SmarterDictType = {
        "requests": row.get("requests") or 0,
        "errors": row.get("errors") or 0,
        "prompt_tokens": row.get("prompt_tokens") or 0,
        "completion_tokens": row.get("completion_tokens") or 0,
        "total_tokens": row.get("total_tokens") or 0,
        "cost": float(cost),
    }
    return retval


def as_date(value: date | datetime) -> date:
    """A truncated time, as its day in UTC.

    A database may return a datetime or a date.
    """
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = value.astimezone(dt_timezone.utc)
        return value.date()
    return value


def report_periods(
    records: QuerySet[ProxyRequestRecord], granularity: Granularity, start: date, end: date
) -> list[ProxyUsagePeriod]:
    """
    The usage of each period of a range, oldest first, with zeros for the periods that have no requests.

    :param records: The records of the range.
    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: One period for each period that the range touches.
    """
    truncate = TRUNCATE[granularity]
    rows = records.annotate(period=truncate("created_at")).values("period").annotate(**sums())
    by_start: dict[date, SmarterDictType] = {}
    for row in rows:
        by_start[as_date(row["period"])] = totals_of(row)
    retval: list[ProxyUsagePeriod] = []
    for first_day in period_starts(granularity, start, end):
        last_day = next_period_start(granularity, first_day) - timedelta(days=1)
        totals = by_start.get(first_day, {})
        retval.append(ProxyUsagePeriod(start=first_day, end=last_day, **totals))
    return retval


def report_users(records: QuerySet[ProxyRequestRecord]) -> list[ProxyUsageUser]:
    """
    Each user's usage, the costliest first.

    :param records: The records.
    :returns: One entry per user.
    """
    rows = records.values("user_profile_id", "username").annotate(**sums()).order_by("-cost", "-total_tokens")
    retval: list[ProxyUsageUser] = []
    for row in rows:
        user = ProxyUsageUser(user_profile_id=row["user_profile_id"], username=row["username"], **totals_of(row))
        retval.append(user)
    return retval


def report_api_keys(records: QuerySet[ProxyRequestRecord]) -> list[ProxyUsageApiKey]:
    """
    Each Smarter API key's usage, the costliest first.

    Requests without a key are one entry, with a null key id.

    :param records: The records.
    :returns: One entry per key.
    """
    rows = records.values("key_id", "key_name").annotate(**sums()).order_by("-cost", "-total_tokens")
    retval: list[ProxyUsageApiKey] = []
    for row in rows:
        key_id: Optional[str] = None
        if row["key_id"] is not None:
            key_id = str(row["key_id"])
        api_key = ProxyUsageApiKey(key_id=key_id, name=row["key_name"], **totals_of(row))
        retval.append(api_key)
    return retval


def report_accounts(records: QuerySet[ProxyRequestRecord]) -> list[ProxyUsageAccount]:
    """
    Each account's usage, the costliest first.

    :param records: The records.
    :returns: One entry per account.
    """
    rows = records.values("account_id", "account__account_number", "account__company_name")
    rows = rows.annotate(**sums()).order_by("-cost", "-total_tokens")
    retval: list[ProxyUsageAccount] = []
    for row in rows:
        account = ProxyUsageAccount(
            account_id=row["account_id"],
            account_number=row["account__account_number"] or "",
            name=row["account__company_name"] or "",
            **totals_of(row),
        )
        retval.append(account)
    return retval


def report_models(records: QuerySet[ProxyRequestRecord]) -> list[ProxyUsageLlmModel]:
    """
    Each LLM model's usage, the costliest first.

    :param records: The records.
    :returns: One entry per model; the requests that no model answered are one entry, with an empty model.
    """
    rows = records.values("model").annotate(**sums()).order_by("-cost", "-total_tokens")
    retval: list[ProxyUsageLlmModel] = []
    for row in rows:
        retval.append(ProxyUsageLlmModel(model=row["model"], **totals_of(row)))
    return retval


def report_paths(records: QuerySet[ProxyRequestRecord]) -> list[ProxyUsagePath]:
    """
    Each path's usage, by method, the costliest first.

    :param records: The records.
    :returns: One entry per method and path.
    """
    rows = records.values("method", "path").annotate(**sums()).order_by("-cost", "-total_tokens", "path")
    retval: list[ProxyUsagePath] = []
    for row in rows:
        retval.append(ProxyUsagePath(method=row["method"], path=row["path"], **totals_of(row)))
    return retval


def report_statuses(records: QuerySet[ProxyRequestRecord]) -> list[ProxyUsageStatus]:
    """
    The failed requests of each HTTP status, the most frequent first.

    :param records: The records.
    :returns: One entry per status of 400 or more.
    """
    failed = records.filter(status__gte=ERROR_STATUS)
    rows = failed.values("status").annotate(requests=Count("id")).order_by("-requests", "status")
    retval: list[ProxyUsageStatus] = []
    for row in rows:
        retval.append(ProxyUsageStatus(status=row["status"], requests=row["requests"]))
    return retval


def build_report(proxy: Proxy, user_profile: UserProfile, query: ProxyUsageQuery) -> ProxyUsageReport:
    """
    A Proxy's usage report, as a user may see it.

    :param proxy: The Proxy.
    :param user_profile: The user's profile.
    :param query: The report's granularity, range and filters.
    :returns: The report.
    :raises ProxyUsageQueryError: if the query can't be answered.
    """
    today = timezone.now().astimezone(dt_timezone.utc).date()
    start, end = report_range(query, today)
    first_time = datetime.combine(start, time.min, tzinfo=dt_timezone.utc)
    after_last_time = datetime.combine(end + timedelta(days=1), time.min, tzinfo=dt_timezone.utc)
    scope = usage_scope(user_profile)
    records = visible_records(proxy, user_profile, scope)
    records = records.filter(created_at__gte=first_time, created_at__lt=after_last_time)
    by_user = filter_by_user(records, query.user)
    by_key = filter_by_api_key(records, query.api_key)
    filtered = filter_by_api_key(by_user, query.api_key)
    overall = filtered.aggregate(**sums())
    report = ProxyUsageReport(
        proxy_id=proxy.pk,
        proxy_name=proxy.name,
        granularity=query.granularity,
        start=start,
        end=end,
        user=query.user,
        api_key=query.api_key,
        scope=scope,
        totals=ProxyUsageTotals(**totals_of(overall)),
        periods=report_periods(filtered, query.granularity, start, end),
        users=report_users(by_key),
        api_keys=report_api_keys(by_user),
        accounts=report_accounts(filtered),
        models=report_models(filtered),
        paths=report_paths(filtered),
        statuses=report_statuses(filtered),
    )
    return report


__all__ = [
    "DEFAULT_PERIODS",
    "MAX_PERIODS",
    "ProxyUsageQueryError",
    "build_report",
    "next_period_start",
    "period_start",
    "period_starts",
    "previous_period_start",
    "report_accounts",
    "report_models",
    "report_paths",
    "report_range",
    "report_statuses",
    "usage_scope",
    "visible_records",
]
