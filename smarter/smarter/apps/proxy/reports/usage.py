"""
A Proxy's usage reports: its requests, errors, tokens and cost, per day, week, month or year.

Nothing is recorded for them that Smarter doesn't keep anyway:

- the requests, and whether they failed, are the Proxy's journal entries (:class:`~smarter.lib.journal.models.SAMJournal`
  rows whose ``resource_locator`` is the Proxy's), which record who sent each one, with which Smarter API key;
- the tokens and the cost are the Proxy's charges (:mod:`smarter.apps.account.reports.charges`), which include its
  guardrails' LLM calls, and whose siblings name the user, the account and the key.

One report answers each of the Usage tab's questions:

- the trend over time, and its detail, one row per period: :attr:`ProxyUsageReport.periods`;
- the same for one user, or one Smarter API key: the ``user`` and ``api_key`` filters;
- which users, keys, accounts and models used the Proxy, and how much: the report's breakdowns;
- which errors it returned: :attr:`ProxyUsageReport.statuses`.

A superuser's report, unfiltered, counts the tokens and cost of every charge that the Proxy ever had, from
:class:`~smarter.apps.account.models.AggregatedCharges` too, as budgets do. Every other figure counts the journaled
requests, which the journal keeps for ``smarter_settings.platform_journal_retention_months``.

A user sees the requests of their own account only, unless they are a superuser, and only their own requests,
unless they administer the account (:func:`~smarter.lib.reports.scope.usage_scope`). Built-in Proxies are shared
with every account, so no account ever sees another account's users. Periods are in UTC, and a week starts on
Monday: :mod:`smarter.lib.reports.periods`, which the Provider's reports share.
"""

from collections.abc import Hashable, Iterable, Mapping
from datetime import date, timedelta
from typing import Optional, TypeVar

from django.db.models import Count, Q, QuerySet

from smarter.apps.account.models import Account, Charge, UserProfile
from smarter.apps.account.reports.charges import (
    ACCOUNT_COLUMN,
    API_KEY_COLUMN,
    USER_COLUMN,
    annotate_siblings,
    api_key_filter_locator,
    charges_of_api_key,
    charges_of_user,
    grouped,
    locator_id,
    model_charges,
    resolve_api_keys,
    resolve_users,
    resource_daily_totals,
    totals_of,
    visible_charges,
)
from smarter.apps.proxy.api.web.reports.usage_contract import (
    ProxyUsageAccount,
    ProxyUsageApiKey,
    ProxyUsageLlmModel,
    ProxyUsagePeriod,
    ProxyUsageQuery,
    ProxyUsageReport,
    ProxyUsageStatus,
    ProxyUsageTotals,
    ProxyUsageUser,
)
from smarter.apps.proxy.models import Proxy
from smarter.lib.journal.enum import SmarterJournalThings
from smarter.lib.journal.models import SAMJournal
from smarter.lib.reports.contract import NO_API_KEY, Granularity, UsageScope
from smarter.lib.reports.periods import (
    TRUNCATE,
    UsageQueryError,
    as_date,
    next_period_start,
    period_start,
    period_starts,
    range_bounds,
    report_range,
    today_utc,
)
from smarter.lib.reports.scope import usage_scope
from smarter.lib.typing import SmarterDictType

ERROR_STATUS = 400
"""The lowest HTTP status that counts as an error."""

ProxyUsageQueryError = UsageQueryError
"""A report that can't be made, e.g. a range that ends before it starts: :class:`~smarter.lib.reports.periods.UsageQueryError`."""

Key = TypeVar("Key", bound=Hashable)

TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens", "cost")
"""The fields of :class:`~smarter.apps.proxy.api.web.reports.usage_contract.ProxyUsageTotals` that charges sum."""


###############################################################################
# Requests: the Proxy's journal entries
###############################################################################
def proxy_entries(proxy: Proxy, start: date, end: date) -> QuerySet[SAMJournal]:
    """
    The journal entries of the requests that a Proxy forwarded, refused, or could not forward, over a range of days.

    :param proxy: The Proxy.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The entries.
    """
    first_time, after_last_time = range_bounds(start, end)
    retval = SAMJournal.objects.filter(
        resource_locator=proxy.record_locator,
        thing=SmarterJournalThings.PROXY.value,
        created_at__gte=first_time,
        created_at__lt=after_last_time,
    )
    return retval


def visible_entries(
    entries: QuerySet[SAMJournal], user_profile: UserProfile, scope: UsageScope
) -> QuerySet[SAMJournal]:
    """
    The entries that a user may see.

    :param entries: The entries.
    :param user_profile: The user's profile.
    :param scope: The user's :func:`~smarter.lib.reports.scope.usage_scope`.
    :returns: The entries.
    """
    if scope == "account":
        account_id = user_profile.account_id  # type: ignore[attr-defined]
        account_users = UserProfile.objects.filter(account_id=account_id).values("user_id")
        return entries.filter(user_id__in=account_users)
    if scope == "own":
        return entries.filter(user_id=user_profile.user_id)  # type: ignore[attr-defined]
    return entries


def entries_of_user(entries: QuerySet[SAMJournal], user: Optional[int]) -> QuerySet[SAMJournal]:
    """
    Only the entries of one user.

    :param entries: The entries.
    :param user: A user's profile id, or None for every entry.
    :returns: The entries; none if the user doesn't exist.
    """
    if user is None:
        return entries
    user_profile = UserProfile.objects.filter(pk=user).first()
    if user_profile is None:
        return entries.none()
    return entries.filter(user_id=user_profile.user_id)  # type: ignore[attr-defined]


def entries_of_api_key(entries: QuerySet[SAMJournal], api_key: Optional[str]) -> QuerySet[SAMJournal]:
    """
    Only the entries of one Smarter API key, or of no key.

    :param entries: The entries.
    :param api_key: A key id, :data:`~smarter.lib.reports.contract.NO_API_KEY`, or None for every entry.
    :returns: The entries.
    :raises UsageQueryError: if the key id is not a UUID.
    """
    if api_key is None:
        return entries
    if api_key == NO_API_KEY:
        return entries.filter(api_key_locator="")
    locator = api_key_filter_locator(api_key)
    return entries.filter(api_key_locator=locator)


def entry_sums() -> SmarterDictType:
    """The aggregates of a set of entries: their requests, and the errors among them."""
    failed = Q(status_code__gte=ERROR_STATUS)
    retval: SmarterDictType = {"requests": Count("key"), "errors": Count("key", filter=failed)}
    return retval


def entry_counts(entries: QuerySet[SAMJournal], column: str) -> dict[object, tuple[int, int]]:
    """
    The requests and errors of each value of a column.

    :param entries: The entries.
    :param column: The column, e.g. ``user_id``.
    :returns: The requests and errors of each value.
    """
    rows = entries.values(column).annotate(**entry_sums())
    retval: dict[object, tuple[int, int]] = {}
    for row in rows:
        retval[row[column]] = (row["requests"], row["errors"])
    return retval


###############################################################################
# Tokens and cost: the Proxy's charges
###############################################################################
def proxy_charges(proxy: Proxy, start: date, end: date) -> QuerySet[Charge]:
    """
    The Proxy's charges for model calls over a range of days, with the resources that each was charged to.

    :param proxy: The Proxy.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The charges, with the columns of :func:`~smarter.apps.account.reports.charges.annotate_siblings`.
    """
    first_time, after_last_time = range_bounds(start, end)
    charges = model_charges(proxy.record_locator, first_time, after_last_time)
    retval = annotate_siblings(charges)
    return retval


def token_totals(row: Mapping[str, object]) -> SmarterDictType:
    """
    The token and cost totals of a row of :func:`~smarter.apps.account.reports.charges.charge_sums`.

    :param row: The row.
    :returns: The :data:`TOKEN_FIELDS`.
    """
    totals = totals_of(row)
    retval: SmarterDictType = {}
    for name in TOKEN_FIELDS:
        retval[name] = totals[name]
    return retval


###############################################################################
# The report
###############################################################################
def merged(counts: Mapping[Key, tuple[int, int]], tokens: Mapping[Key, SmarterDictType]) -> dict[Key, SmarterDictType]:
    """
    The requests and errors of each value, from the entries, beside its tokens and cost, from the charges.

    :param counts: Each value's requests and errors.
    :param tokens: Each value's :func:`token_totals`.
    :returns: Each value's fields of :class:`~smarter.apps.proxy.api.web.reports.usage_contract.ProxyUsageTotals`,
        for every value of either.
    """
    retval: dict[Key, SmarterDictType] = {}
    for value in list(counts) + list(tokens):
        if value in retval:
            continue
        requests, errors = counts.get(value, (0, 0))
        totals: SmarterDictType = {"requests": requests, "errors": errors}
        for name in TOKEN_FIELDS:
            totals[name] = 0
        totals.update(tokens.get(value, {}))
        retval[value] = totals
    return retval


def costliest_first(rows: Iterable[tuple[Key, SmarterDictType]]) -> list[tuple[Key, SmarterDictType]]:
    """
    Breakdown rows, the costliest first, then the most requested.

    :param rows: The rows: a value, and its totals.
    :returns: The rows, sorted.
    """
    retval = sorted(rows, key=lambda row: (-row[1]["cost"], -row[1]["requests"], -row[1]["total_tokens"]))
    return retval


def empty_periods(granularity: Granularity, start: date, end: date) -> dict[date, ProxyUsagePeriod]:
    """
    A period with no usage for each period that a range touches, by its first day.

    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The periods, oldest first.
    """
    retval: dict[date, ProxyUsagePeriod] = {}
    for first_day in period_starts(granularity, start, end):
        last_day = next_period_start(granularity, first_day) - timedelta(days=1)
        retval[first_day] = ProxyUsagePeriod(start=first_day, end=last_day)
    return retval


def add_tokens(period: ProxyUsagePeriod, totals: Mapping[str, object]) -> None:
    """
    Add tokens and cost to a period.

    :param period: The period.
    :param totals: The :data:`TOKEN_FIELDS` to add.
    """
    for name in TOKEN_FIELDS:
        current = getattr(period, name)
        setattr(period, name, current + totals[name])  # type: ignore[operator]


def report_periods(
    entries: QuerySet[SAMJournal],
    charges: QuerySet[Charge],
    granularity: Granularity,
    start: date,
    end: date,
    whole: Optional[Proxy] = None,
) -> list[ProxyUsagePeriod]:
    """
    The usage of each period of a range, oldest first, with zeros for the periods that have none.

    :param entries: The entries of the range.
    :param charges: The charges of the range.
    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :param whole: The Proxy, to count the tokens and cost of every one of its charges, journaled or not, rather than
        ``charges``; None for a filtered report.
    :returns: One period for each period that the range touches.
    """
    truncate = TRUNCATE[granularity]
    by_start = empty_periods(granularity, start, end)
    entry_rows = entries.annotate(period=truncate("created_at")).values("period").annotate(**entry_sums())
    for entry_row in entry_rows:
        counts: SmarterDictType = dict(entry_row)
        period = by_start.get(as_date(counts["period"]))
        if period is not None:
            period.requests += counts["requests"]
            period.errors += counts["errors"]
    if whole is not None:
        days = resource_daily_totals(whole.record_locator, start, end)
        for day, day_totals in days.items():
            period = by_start.get(period_start(granularity, day))
            if period is not None:
                add_tokens(period, vars(day_totals) | {"cost": float(day_totals.cost)})
        return list(by_start.values())
    charge_rows = grouped(charges.annotate(period=truncate("created_at")), "period")
    for charge_row in charge_rows:
        period = by_start.get(as_date(charge_row["period"]))
        if period is not None:
            add_tokens(period, token_totals(charge_row))
    return list(by_start.values())


def sum_periods(periods: list[ProxyUsagePeriod]) -> ProxyUsageTotals:
    """
    The totals of a range's periods.

    :param periods: The periods.
    :returns: Their sums.
    """
    retval = ProxyUsageTotals()
    for period in periods:
        retval.requests += period.requests
        retval.errors += period.errors
        add_tokens(retval, period.model_dump(by_alias=False))  # type: ignore[arg-type]
    return retval


def first_profiles(user_ids: Iterable[object]) -> dict[object, SmarterDictType]:
    """
    The profile of each of some users: the first, for a user with several.

    :param user_ids: The users' ids.
    :returns: Each user's profile: its ``id``, ``account_id`` and ``user__username``.
    """
    ids = [user_id for user_id in user_ids if user_id is not None]
    rows = (
        UserProfile.objects.filter(user_id__in=ids)
        .order_by("id")
        .values("id", "user_id", "account_id", "user__username")
    )
    retval: dict[object, SmarterDictType] = {}
    for row in rows:
        retval.setdefault(row["user_id"], row)
    return retval


def report_users(entries: QuerySet[SAMJournal], charges: QuerySet[Charge]) -> list[ProxyUsageUser]:
    """
    Each user's usage, the costliest first.

    :param entries: The entries.
    :param charges: The charges.
    :returns: One entry per user; the tokens of unjournaled requests, or of deleted users, are one entry, with a
        null id.
    """
    counts = entry_counts(entries, "user_id")
    rows = grouped(charges, USER_COLUMN)
    charged = resolve_users(row[USER_COLUMN] for row in rows)
    tokens: dict[object, SmarterDictType] = {}
    for row in rows:
        charged_user_id = charged[row[USER_COLUMN]].user_id
        tokens[charged_user_id] = token_totals(row)
    totals_by_user = merged(counts, tokens)
    profiles = first_profiles(totals_by_user)
    retval: list[ProxyUsageUser] = []
    for user_id_key, totals in costliest_first(totals_by_user.items()):
        profile = profiles.get(user_id_key)
        if profile is None:
            retval.append(ProxyUsageUser(user_profile_id=None, username="", **totals))
            continue
        retval.append(ProxyUsageUser(user_profile_id=profile["id"], username=profile["user__username"], **totals))
    return retval


def report_api_keys(entries: QuerySet[SAMJournal], charges: QuerySet[Charge]) -> list[ProxyUsageApiKey]:
    """
    Each Smarter API key's usage, the costliest first.

    :param entries: The entries.
    :param charges: The charges.
    :returns: One entry per key; the requests without a key are one entry, with a null key id.
    """
    counts: dict[Optional[str], tuple[int, int]] = {}
    for locator, count in entry_counts(entries, "api_key_locator").items():
        counts[str(locator) or None] = count
    tokens: dict[Optional[str], SmarterDictType] = {}
    for row in grouped(charges, API_KEY_COLUMN):
        tokens[row[API_KEY_COLUMN]] = token_totals(row)
    totals_by_key = merged(counts, tokens)
    api_keys = resolve_api_keys(totals_by_key)
    retval: list[ProxyUsageApiKey] = []
    for locator, totals in costliest_first(totals_by_key.items()):
        api_key = api_keys[locator]
        retval.append(ProxyUsageApiKey(key_id=api_key.key_id, name=api_key.name, **totals))
    return retval


def report_accounts(entries: QuerySet[SAMJournal], charges: QuerySet[Charge]) -> list[ProxyUsageAccount]:
    """
    Each account's usage, the costliest first.

    A request's account is its user's: the account of the user's profile.

    :param entries: The entries.
    :param charges: The charges.
    :returns: One entry per account; the tokens of unjournaled requests are one entry, with a null account id.
    """
    user_counts = entry_counts(entries, "user_id")
    profiles = first_profiles(user_counts)
    counts: dict[object, tuple[int, int]] = {}
    for user_id, (requests, errors) in user_counts.items():
        profile = profiles.get(user_id)
        account_id = profile["account_id"] if profile is not None else None
        previous_requests, previous_errors = counts.get(account_id, (0, 0))
        counts[account_id] = (previous_requests + requests, previous_errors + errors)
    tokens: dict[object, SmarterDictType] = {}
    for row in grouped(charges, ACCOUNT_COLUMN):
        account_id = locator_account_id(row[ACCOUNT_COLUMN])
        tokens[account_id] = token_totals(row)
    totals_by_account = merged(counts, tokens)
    ids = [int(account_id) for account_id in totals_by_account if isinstance(account_id, int)]
    names: dict[object, SmarterDictType] = {}
    for account_row in Account.objects.filter(id__in=ids).values("id", "account_number", "company_name"):
        names[account_row["id"]] = dict(account_row)
    retval: list[ProxyUsageAccount] = []
    for account_id, totals in costliest_first(totals_by_account.items()):
        found = names.get(account_id)
        if found is None:
            retval.append(ProxyUsageAccount(account_id=None, account_number="", name="", **totals))
            continue
        account_number = found["account_number"] or ""
        name = found["company_name"] or ""
        retval.append(ProxyUsageAccount(account_id=found["id"], account_number=account_number, name=name, **totals))
    return retval


def locator_account_id(record_locator: Optional[str]) -> Optional[int]:
    """
    The id of the account that a record locator names.

    :param record_locator: An account's locator, or None.
    :returns: The id, or None.
    """
    retval = locator_id(Account, record_locator)
    return retval


def report_models(charges: QuerySet[Charge]) -> list[ProxyUsageLlmModel]:
    """
    Each LLM model's usage, the costliest first: its calls, the guardrails' included, as its requests.

    :param charges: The charges.
    :returns: One entry per model.
    """
    retval: list[ProxyUsageLlmModel] = []
    for row in grouped(charges, "model"):
        totals = token_totals(row)
        retval.append(ProxyUsageLlmModel(model=row["model"], requests=row["requests"], errors=0, **totals))
    return retval


def report_statuses(entries: QuerySet[SAMJournal]) -> list[ProxyUsageStatus]:
    """
    The failed requests of each HTTP status, the most frequent first.

    :param entries: The entries.
    :returns: One entry per status of 400 or more.
    """
    failed = entries.filter(status_code__gte=ERROR_STATUS)
    rows = failed.values("status_code").annotate(requests=Count("key")).order_by("-requests", "status_code")
    retval: list[ProxyUsageStatus] = []
    for row in rows:
        retval.append(ProxyUsageStatus(status=row["status_code"], requests=row["requests"]))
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
    start, end = report_range(query.granularity, query.start, query.end, today_utc())
    scope = usage_scope(user_profile)
    entries = visible_entries(proxy_entries(proxy, start, end), user_profile, scope)
    entries_by_user = entries_of_user(entries, query.user)
    entries_by_key = entries_of_api_key(entries, query.api_key)
    filtered_entries = entries_of_api_key(entries_by_user, query.api_key)
    charges = visible_charges(proxy_charges(proxy, start, end), user_profile, scope)
    charges_by_user = charges_of_user(charges, query.user)
    charges_by_key = charges_of_api_key(charges, query.api_key)
    filtered_charges = charges_of_api_key(charges_by_user, query.api_key)
    whole: Optional[Proxy] = None
    if scope == "all" and query.user is None and query.api_key is None:
        whole = proxy
    periods = report_periods(filtered_entries, filtered_charges, query.granularity, start, end, whole)
    report = ProxyUsageReport(
        proxy_id=proxy.pk,
        proxy_name=proxy.name,
        granularity=query.granularity,
        start=start,
        end=end,
        user=query.user,
        api_key=query.api_key,
        scope=scope,
        totals=sum_periods(periods),
        periods=periods,
        users=report_users(entries_by_key, charges_by_key),
        api_keys=report_api_keys(entries_by_user, charges_by_user),
        accounts=report_accounts(filtered_entries, filtered_charges),
        models=report_models(filtered_charges),
        statuses=report_statuses(filtered_entries),
    )
    return report


__all__ = [
    "ERROR_STATUS",
    "TOKEN_FIELDS",
    "ProxyUsageQueryError",
    "build_report",
    "costliest_first",
    "entries_of_api_key",
    "entries_of_user",
    "entry_counts",
    "entry_sums",
    "first_profiles",
    "merged",
    "proxy_charges",
    "proxy_entries",
    "report_accounts",
    "report_api_keys",
    "report_models",
    "report_periods",
    "report_statuses",
    "report_users",
    "sum_periods",
    "token_totals",
    "visible_entries",
]
