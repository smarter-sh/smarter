"""
The usage reports of LLMClients, Smarter API keys, CustomDomains, Extensions, LLM tools and MCPClients.

Nothing is recorded for them that Smarter doesn't keep anyway:

- the requests, and whether they failed, are journal entries (:class:`~smarter.lib.journal.models.SAMJournal`), which
  record who sent each one, with which Smarter API key, to which resource;
- the calls, their tokens and their cost are charges (:mod:`smarter.apps.account.reports.charges`): one per LLM
  call, a guardrail's included, for each resource that the call used, or for a tool, one per call of the tool, with
  the tokens of the LLM call that called it. A request's charges carry its journal entry's key, so that its siblings
  name the user, the account, the API key, the Provider and the LLMClient, Proxy or Guardrail.

What a kind of resource counts is a :class:`ResourceReportKind`: which charges are its own, which journal entries
are its requests, which resources it may be read by, and which breakdowns apply to it. Each app defines its kind in
its own ``reports`` package, and its web api's views (:mod:`smarter.lib.reports.engine.views`) build three reports from it:

- :func:`build_usage_report`: one resource's usage per day, week, month or year, and who and what used it;
- :func:`build_history_page`: one resource's requests, newest first, a page at a time;
- :func:`build_summary`: the usage of every resource of the kind that the user may read, unused ones too.

A superuser's unfiltered calls, tokens and cost count every charge that the resource ever had, from
:class:`~smarter.apps.account.models.AggregatedCharges` too, as budgets do. Every other figure counts the journaled
requests, which the journal keeps for ``smarter_settings.platform_journal_retention_months``. A user sees the
requests of their own account only, unless they are a superuser, and only their own requests, unless they
administer the account (:func:`~smarter.lib.reports.scope.usage_scope`). Periods are in UTC, and a week starts on
Monday: :mod:`smarter.lib.reports.periods`.

These reports are not part of any scheduled distribution: they are read in the web console, on demand.
"""

from collections.abc import Hashable, Iterable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional, TypeVar

from django.db.models import (
    CharField,
    Count,
    Exists,
    Max,
    Model,
    OuterRef,
    Q,
    QuerySet,
    Sum,
)
from django.db.models.expressions import BaseExpression
from django.db.models.functions import Coalesce

from smarter.apps.account.models import Account, Charge, ChargeTypes, UserProfile
from smarter.apps.account.models.charge import get_daily_actuals
from smarter.apps.account.reports.charges import (
    ACCOUNT_COLUMN,
    API_KEY_COLUMN,
    USER_COLUMN,
    annotate_siblings,
    call_sibling_locator,
    charges_of_api_key,
    charges_of_user,
    locator_id,
    resolve_api_keys,
    resolve_users,
    resource_charges,
    resource_daily_totals,
    visible_charges,
)
from smarter.lib.journal.enum import SmarterJournalThings
from smarter.lib.journal.models import SAMJournal
from smarter.lib.reports.contract import Granularity, UsageScope
from smarter.lib.reports.engine.contract import (
    Breakdown,
    ReportKind,
    ResourceHistoryEntry,
    ResourceHistoryPage,
    ResourceHistoryQuery,
    ResourceSummaryQuery,
    ResourceSummaryRow,
    ResourceUsageAccount,
    ResourceUsageApiKey,
    ResourceUsageCommand,
    ResourceUsageLlmModel,
    ResourceUsagePeriod,
    ResourceUsageQuery,
    ResourceUsageRelated,
    ResourceUsageReport,
    ResourceUsageStatus,
    ResourceUsageSummary,
    ResourceUsageTotals,
    ResourceUsageUser,
)
from smarter.lib.reports.engine.resources import TOOL_KINDS, resolve_resources
from smarter.lib.reports.entries import (
    ERROR_STATUS,
    entries_of_api_key,
    entries_of_user,
    entry_counts,
    entry_sums,
    first_profiles,
    page_of,
    visible_entries,
)
from smarter.lib.reports.periods import (
    TRUNCATE,
    as_date,
    next_period_start,
    period_start,
    period_starts,
    range_bounds,
    report_range,
    today_utc,
)
from smarter.lib.reports.remainder import UNATTRIBUTED, with_unattributed
from smarter.lib.reports.scope import usage_scope
from smarter.lib.typing import SmarterDictType

Key = TypeVar("Key", bound=Hashable)
Row = TypeVar("Row", bound=ResourceUsageTotals)

PROVIDER_COLUMN = "provider_locator"
"""The column that holds the record locator of the Provider that answered a charge's LLM call."""

SOURCE_COLUMN = "source_locator"
"""The column that holds the record locator of the LLMClient, Proxy or Guardrail that made a charge's call."""

UNATTRIBUTED_USERNAME = UNATTRIBUTED
"""The username of the entry of ``users`` for the requests and calls that no user can be named for."""

CALL_FIELDS = ("calls", "prompt_tokens", "completion_tokens", "total_tokens", "cost", "unpriced_calls")
"""The fields of :class:`~smarter.lib.reports.engine.contract.ResourceUsageTotals` that charges sum."""

TOTALS_FIELDS = ("requests", "errors") + CALL_FIELDS
"""Every field of :class:`~smarter.lib.reports.engine.contract.ResourceUsageTotals`."""

TOOL_CHARGE_TYPES = (ChargeTypes.PLUGIN.value, ChargeTypes.TOOL.value)
"""The types of a tool's charges: a plugin's, or an MCPClient's, Extension's or Vectorsearch's."""


###############################################################################
# What a kind of resource counts
###############################################################################
CLI_PROMPT_THINGS = (SmarterJournalThings.PROMPT.value, SmarterJournalThings.PROMPT_CONFIG.value)
"""The things of a cli prompt's own journal entries, which name the LLMClient that the prompt was sent to.

The LLMClient's own entry of the prompt, whose thing is ``LLMClient``, is the request that its reports count.
"""


class ResourceReportKind:
    """
    What the reports of one kind of resource count, and who may read them.

    A subclass names its kind and model, and says which resources a user may read. By default, a resource's charges
    are its LLM calls (completion charges to its record locator), and its requests are the journal entries that were
    sent to it (``SAMJournal.resource_locator``). A tool's kind sets :attr:`is_tool`: its charges are its own calls,
    and its requests are the entries whose LLM called it.
    """

    kind: ReportKind
    """The kind's name in the reports' JSON."""

    model: type[Model]
    """The resources' Django model."""

    charge_types: tuple[str, ...] = (ChargeTypes.PROMPT_COMPLETION.value,)
    """The types of the resource's own charges."""

    lookup_field: str = "pk"
    """The field of a resource that its reports' urls name it by, e.g. an API key's ``key_id``."""

    entry_column: str = "resource_locator"
    """The column of a journal entry that names the resource, for a kind that isn't a tool."""

    is_tool: bool = False
    """Whether the resource is a tool, whose charges are its calls, and whose requests are its callers'."""

    breakdowns: tuple[Breakdown, ...] = (
        "users",
        "apiKeys",
        "accounts",
        "models",
        "providers",
        "sources",
        "tools",
        "commands",
        "statuses",
    )
    """The breakdowns that apply to the kind; the others are empty."""

    def readable(self, user_profile: UserProfile) -> QuerySet:
        """
        The resources of the kind that a user may read, and so report on.

        :param user_profile: The user's profile.
        :returns: Every resource for a superuser, else those that the model's manager says that they may read
            (``with_read_permission_for``).
        """
        manager = self.model.objects  # type: ignore[attr-defined]
        user = user_profile.user
        if user.is_superuser:
            return manager.all()
        retval = manager.with_read_permission_for(user)  # pyright: ignore[reportAttributeAccessIssue]
        return retval

    def id_of(self, resource: Model) -> str:
        """
        A resource's identifier in its reports' urls: its :attr:`lookup_field`.

        :param resource: The resource.
        :returns: The identifier, as text.
        """
        retval = str(getattr(resource, self.lookup_field))
        return retval

    def name_of(self, resource: Model) -> str:
        """
        A resource's name, in its reports.

        :param resource: The resource.
        :returns: Its name.
        """
        retval = str(getattr(resource, "name", ""))
        return retval

    def locators(self, resource: Model) -> list[str]:
        """
        The record locators whose charges, and journal entries, are the resource's.

        :param resource: The resource.
        :returns: Its own record locator, by default.
        """
        retval = [resource.record_locator]  # type: ignore[attr-defined]
        return retval

    def source_column(self) -> Optional[BaseExpression]:
        """
        The column of a charge that names the source of its call, for the ``sources`` breakdown.

        :returns: The Guardrail that made the call, else the LLMClient or Proxy that the request was sent to, by
            default; None for no sources.
        """
        retval = Coalesce(
            call_sibling_locator("guardrail"),
            call_sibling_locator("llmclient", "proxy"),
            output_field=CharField(),
        )
        return retval

    def charges(self, locators: list[str], first_time: datetime, after_last_time: datetime) -> QuerySet[Charge]:
        """
        The resource's own charges over a range of time, with the columns that the reports group them by.

        :param locators: The resource's record locators.
        :param first_time: The range's first moment.
        :param after_last_time: The moment after the range.
        :returns: The charges, with the columns of
            :func:`~smarter.apps.account.reports.charges.annotate_siblings`, :data:`PROVIDER_COLUMN` and
            :data:`SOURCE_COLUMN`.
        """
        charges = resource_charges(locators, self.charge_types, first_time, after_last_time)
        columns: dict[str, BaseExpression] = {PROVIDER_COLUMN: call_sibling_locator("provider")}
        source = self.source_column()
        if source is not None:
            columns[SOURCE_COLUMN] = source
        retval = annotate_siblings(charges, **columns)
        return retval

    def entries(self, locators: list[str]) -> QuerySet[SAMJournal]:
        """
        The resource's requests, over all time: the journal entries that were sent to it, or for a tool, that called it.

        :param locators: The resource's record locators.
        :returns: The entries.
        """
        if self.is_tool:
            keys = Charge.objects.filter(
                resource_locator__in=locators, charge_type__in=list(self.charge_types), journal_key__isnull=False
            ).values("journal_key")
            return SAMJournal.objects.filter(key__in=keys)
        condition = {f"{self.entry_column}__in": locators}
        entries = SAMJournal.objects.filter(**condition)
        # a cli prompt's own entries name its LLMClient too, but the LLMClient's entry of the prompt is its request.
        retval = entries.exclude(thing__in=CLI_PROMPT_THINGS)
        return retval


class ToolReportKind(ResourceReportKind):
    """
    What the reports of a kind of tool count: a plugin, an MCPClient or an Extension, which an LLM calls.

    Its charges are its own calls, each with the tokens of the LLM call that called it. Its requests are the journal
    entries whose LLM called it, which its charges' journal keys name, and its sources are the LLMClients and Proxies
    that sent them.
    """

    is_tool = True

    breakdowns: tuple[Breakdown, ...] = (
        "users",
        "apiKeys",
        "accounts",
        "models",
        "providers",
        "sources",
        "statuses",
    )

    def source_column(self) -> Optional[BaseExpression]:
        """The LLMClient or Proxy whose LLM call called the tool."""
        retval = call_sibling_locator("llmclient", "proxy")
        return retval


###############################################################################
# Sums
###############################################################################
def call_sums() -> SmarterDictType:
    """
    The aggregates of a set of charges, one call per charge.

    :returns: For ``aggregate()`` and ``annotate()``: calls, keys (the requests that made them), the token sums, cost
        and unpriced_calls.
    """
    unpriced = Q(total_cost=0, total_tokens__gt=0)
    retval: SmarterDictType = {
        "calls": Count("id"),
        "keys": Count("journal_key", distinct=True),
        "prompt_token_sum": Sum("prompt_tokens"),
        "completion_token_sum": Sum("completion_tokens"),
        "token_sum": Sum("total_tokens"),
        "cost_sum": Sum("total_cost"),
        "unpriced_calls": Count("id", filter=unpriced),
    }
    return retval


def call_totals(row: Mapping[str, object]) -> SmarterDictType:
    """
    The :data:`CALL_FIELDS` of a row of :func:`call_sums`, with zero for a sum of no charges.

    :param row: The row.
    :returns: The fields.
    """
    cost = row.get("cost_sum") or Decimal("0")
    retval: SmarterDictType = {
        "calls": row.get("calls") or 0,
        "prompt_tokens": row.get("prompt_token_sum") or 0,
        "completion_tokens": row.get("completion_token_sum") or 0,
        "total_tokens": row.get("token_sum") or 0,
        "cost": float(cost),  # type: ignore[arg-type]
        "unpriced_calls": row.get("unpriced_calls") or 0,
    }
    return retval


def grouped_calls(charges: QuerySet[Charge], column: str) -> list[SmarterDictType]:
    """
    The sums of the charges of each value of a column.

    :param charges: The charges.
    :param column: The column, e.g. :data:`~smarter.apps.account.reports.charges.USER_COLUMN` or ``model``.
    :returns: One row per value, with the column and :func:`call_sums`.
    """
    rows = charges.values(column).annotate(**call_sums()).order_by(column)
    retval = [dict(row) for row in rows]
    return retval


def empty_totals() -> SmarterDictType:
    """Every field of a total, at zero."""
    retval: SmarterDictType = {}
    for name in TOTALS_FIELDS:
        retval[name] = 0
    retval["cost"] = 0.0
    return retval


def merged(counts: Mapping[Key, tuple[int, int]], calls: Mapping[Key, SmarterDictType]) -> dict[Key, SmarterDictType]:
    """
    The requests and errors of each value, from the entries, beside its calls, tokens and cost, from the charges.

    :param counts: Each value's requests and errors.
    :param calls: Each value's :func:`call_totals`.
    :returns: Each value's :data:`TOTALS_FIELDS`, for every value of either.
    """
    retval: dict[Key, SmarterDictType] = {}
    for value in list(counts) + list(calls):
        if value in retval:
            continue
        totals = empty_totals()
        requests, errors = counts.get(value, (0, 0))
        totals["requests"] = requests
        totals["errors"] = errors
        totals.update(calls.get(value, {}))
        retval[value] = totals
    return retval


def add_to(totals: Mapping[Key, SmarterDictType], key: Key, more: Mapping[str, object]) -> None:
    """
    Add some totals to a value's, field by field.

    :param totals: Each value's totals, which this changes.
    :param key: The value.
    :param more: The totals to add.
    """
    current = totals[key]
    for name in TOTALS_FIELDS:
        current[name] = current[name] + more.get(name, 0)  # type: ignore[operator]


def costliest_first(rows: Iterable[tuple[Key, SmarterDictType]]) -> list[tuple[Key, SmarterDictType]]:
    """
    Breakdown rows, the costliest first, then the most requested, then the most tokens.

    :param rows: The rows: a value, and its totals.
    :returns: The rows, sorted.
    """
    retval = sorted(
        rows, key=lambda row: (-row[1]["cost"], -row[1]["requests"], -row[1]["calls"], -row[1]["total_tokens"])
    )
    return retval


###############################################################################
# Periods and totals
###############################################################################
def empty_periods(granularity: Granularity, start: date, end: date) -> dict[date, ResourceUsagePeriod]:
    """
    A period with no usage for each period that a range touches, by its first day.

    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The periods, oldest first.
    """
    retval: dict[date, ResourceUsagePeriod] = {}
    for first_day in period_starts(granularity, start, end):
        last_day = next_period_start(granularity, first_day) - timedelta(days=1)
        retval[first_day] = ResourceUsagePeriod(start=first_day, end=last_day)
    return retval


def add_calls(period: ResourceUsageTotals, totals: Mapping[str, object]) -> None:
    """
    Add calls, tokens and cost to a period, or to totals.

    :param period: The period.
    :param totals: The :data:`CALL_FIELDS` to add; a missing one adds nothing.
    """
    for name in CALL_FIELDS:
        current = getattr(period, name)
        setattr(period, name, current + totals.get(name, 0))  # type: ignore[operator]


def report_periods(
    entries: QuerySet[SAMJournal],
    charges: QuerySet[Charge],
    granularity: Granularity,
    start: date,
    end: date,
    whole_locators: Optional[list[str]] = None,
) -> list[ResourceUsagePeriod]:
    """
    The usage of each period of a range, oldest first, with zeros for the periods that have none.

    :param entries: The entries of the range.
    :param charges: The charges of the range.
    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :param whole_locators: The resource's record locators, to count the calls, tokens and cost of every one of its
        charges, journaled or not, rather than ``charges``; None for a filtered report.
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
    charge_rows = grouped_calls(charges.annotate(period=truncate("created_at")), "period")
    if whole_locators is None:
        for charge_row in charge_rows:
            period = by_start.get(as_date(charge_row["period"]))
            if period is not None:
                add_calls(period, call_totals(charge_row))
        return list(by_start.values())
    # unpriced calls are only known from the charges that are kept.
    for charge_row in charge_rows:
        period = by_start.get(as_date(charge_row["period"]))
        if period is not None:
            period.unpriced_calls += charge_row["unpriced_calls"] or 0
    add_whole_calls(by_start, whole_locators, granularity, start, end)
    return list(by_start.values())


def add_whole_calls(
    by_start: dict[date, ResourceUsagePeriod], locators: list[str], granularity: Granularity, start: date, end: date
) -> None:
    """
    Add the calls, tokens and cost of every charge of some resources, aggregated or not, to the periods of a range.

    :param by_start: The periods, by their first day, which this changes.
    :param locators: The resources' record locators.
    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    """
    for locator in locators:
        days = resource_daily_totals(locator, start, end)
        for day, day_totals in days.items():
            period = by_start.get(period_start(granularity, day))
            if period is None:
                continue
            period.calls += day_totals.requests
            period.prompt_tokens += day_totals.prompt_tokens
            period.completion_tokens += day_totals.completion_tokens
            period.total_tokens += day_totals.total_tokens
            period.cost += float(day_totals.cost)


def sum_periods(periods: list[ResourceUsagePeriod]) -> ResourceUsageTotals:
    """
    The totals of a range's periods.

    :param periods: The periods.
    :returns: Their sums.
    """
    retval = ResourceUsageTotals()
    for period in periods:
        retval.requests += period.requests
        retval.errors += period.errors
        add_calls(retval, period.model_dump(by_alias=False))
    return retval


def costliest_rows(rows: list[Row]) -> list[Row]:
    """
    Breakdown rows, the costliest first, then the most requested, then the most tokens.

    :param rows: The rows.
    :returns: The rows, sorted.
    """
    retval = sorted(rows, key=lambda row: (-row.cost, -row.requests, -row.calls, -row.total_tokens))
    return retval


###############################################################################
# Breakdowns
###############################################################################
def calls_by_user(charges: QuerySet[Charge]) -> dict[object, SmarterDictType]:
    """
    The calls, tokens and cost of each user that the charges were charged to.

    :param charges: The charges, with :data:`~smarter.apps.account.reports.charges.USER_COLUMN`.
    :returns: Each user's :func:`call_totals`, by user id; None for no user, or a deleted one.
    """
    rows = grouped_calls(charges, USER_COLUMN)
    charged = resolve_users(row[USER_COLUMN] for row in rows)
    retval: dict[object, SmarterDictType] = {}
    for row in rows:
        charged_user_id = charged[row[USER_COLUMN]].user_id
        totals = call_totals(row)
        if charged_user_id not in retval:
            retval[charged_user_id] = totals
            continue
        # several deleted users, or none, are the same unattributed entry.
        for name, value in totals.items():
            retval[charged_user_id][name] += value
    return retval


def report_users(
    entries: QuerySet[SAMJournal], charges: QuerySet[Charge], totals: Optional[ResourceUsageTotals] = None
) -> list[ResourceUsageUser]:
    """
    Each user's usage, the costliest first, and the usage that no user can be named for.

    The requests of anonymous callers, the calls of unjournaled requests, and those of deleted users have no user:
    they are one entry, with a null id and the username :data:`UNATTRIBUTED_USERNAME`. A whole report's totals count
    every charge, aggregated or not, so they can be more than its users' sums: the difference joins that entry, so
    that the users always add up to the totals.

    :param entries: The entries.
    :param charges: The charges.
    :param totals: The report's totals; None when the users aren't meant to add up to them: a report of one user.
    :returns: One entry per user, and one for the unattributed usage, if there is any.
    """
    counts = entry_counts(entries, "user_id")
    calls = calls_by_user(charges)
    totals_by_user = merged(counts, calls)
    profiles = first_profiles(totals_by_user)
    attributed: list[ResourceUsageUser] = []
    unattributed = empty_totals()
    for user_id_key, user_totals in totals_by_user.items():
        profile = profiles.get(user_id_key)
        if profile is None:
            for name in TOTALS_FIELDS:
                unattributed[name] += user_totals[name]
            continue
        entry = ResourceUsageUser(user_profile_id=profile["id"], username=profile["user__username"], **user_totals)
        attributed.append(entry)
    with_unattributed(
        attributed,
        unattributed,
        totals,
        TOTALS_FIELDS,
        lambda values: ResourceUsageUser(user_profile_id=None, username=UNATTRIBUTED_USERNAME, **values),
    )
    return costliest_rows(attributed)


def report_api_keys(
    entries: QuerySet[SAMJournal], charges: QuerySet[Charge], totals: Optional[ResourceUsageTotals] = None
) -> list[ResourceUsageApiKey]:
    """
    Each Smarter API key's usage, the costliest first.

    The requests without a key and the part of the totals that no key can be named for are one
    entry, with a null key id and the name :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.

    :param entries: The entries.
    :param charges: The charges.
    :param totals: The report's totals; None when the keys aren't meant to add up to them: a report of one key.
    :returns: One entry per key, and one for the unattributed usage, if there is any.
    """
    counts: dict[Optional[str], tuple[int, int]] = {}
    for locator, count in entry_counts(entries, "api_key_locator").items():
        counts[str(locator) or None] = count
    calls: dict[Optional[str], SmarterDictType] = {}
    for row in grouped_calls(charges, API_KEY_COLUMN):
        calls[row[API_KEY_COLUMN]] = call_totals(row)
    totals_by_key = merged(counts, calls)
    api_keys = resolve_api_keys(totals_by_key)
    attributed: list[ResourceUsageApiKey] = []
    unattributed = empty_totals()
    for locator, key_totals in totals_by_key.items():
        api_key = api_keys[locator]
        if api_key.key_id is None:
            for name in TOTALS_FIELDS:
                unattributed[name] += key_totals[name]
            continue
        attributed.append(ResourceUsageApiKey(key_id=api_key.key_id, name=api_key.name, **key_totals))
    with_unattributed(
        attributed,
        unattributed,
        totals,
        TOTALS_FIELDS,
        lambda values: ResourceUsageApiKey(key_id=None, name=UNATTRIBUTED, **values),
    )
    return costliest_rows(attributed)


def report_accounts(
    entries: QuerySet[SAMJournal], charges: QuerySet[Charge], totals: Optional[ResourceUsageTotals] = None
) -> list[ResourceUsageAccount]:
    """
    Each account's usage, the costliest first.

    A request's account is its user's: the account of the user's profile. The usage of no account, or a deleted one,
    and the part of the totals that no account can be named for are one entry, with a null id, no account number and
    the name :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.

    :param entries: The entries.
    :param charges: The charges.
    :param totals: The report's totals; None to leave out the part that the entries and charges don't count.
    :returns: One entry per account, and one for the unattributed usage, if there is any.
    """
    user_counts = entry_counts(entries, "user_id")
    profiles = first_profiles(user_counts)
    counts: dict[Optional[int], tuple[int, int]] = {}
    for user_id, (requests, errors) in user_counts.items():
        profile = profiles.get(user_id)
        account_id = profile["account_id"] if profile is not None else None
        previous_requests, previous_errors = counts.get(account_id, (0, 0))
        counts[account_id] = (previous_requests + requests, previous_errors + errors)
    calls: dict[Optional[int], SmarterDictType] = {}
    for row in grouped_calls(charges, ACCOUNT_COLUMN):
        account_id = locator_id(Account, row[ACCOUNT_COLUMN])
        calls[account_id] = call_totals(row)
    totals_by_account = merged(counts, calls)
    ids = [account_id for account_id in totals_by_account if account_id is not None]
    names: dict[int, SmarterDictType] = {}
    for account_row in Account.objects.filter(id__in=ids).values("id", "account_number", "company_name"):
        names[account_row["id"]] = dict(account_row)
    by_account: dict[Optional[int], SmarterDictType] = {}
    for account_id, account_totals in totals_by_account.items():
        found_id = account_id if account_id in names else None
        if found_id not in by_account:
            by_account[found_id] = empty_totals()
        add_to(by_account, found_id, account_totals)
    attributed: list[ResourceUsageAccount] = []
    for account_id, account_totals in by_account.items():
        if account_id is None:
            continue
        found = names[account_id]
        account_number = found["account_number"] or ""
        name = found["company_name"] or ""
        attributed.append(
            ResourceUsageAccount(account_id=account_id, account_number=account_number, name=name, **account_totals)
        )
    with_unattributed(
        attributed,
        by_account.get(None, {}),
        totals,
        TOTALS_FIELDS,
        lambda values: ResourceUsageAccount(account_id=None, account_number="", name=UNATTRIBUTED, **values),
    )
    return costliest_rows(attributed)


def charge_only_totals(row: Mapping[str, object]) -> SmarterDictType:
    """
    The totals of a breakdown that only charges know of, e.g. by model: the requests are those that made the calls.

    :param row: A row of :func:`call_sums`.
    :returns: The :data:`TOTALS_FIELDS`, with no errors.
    """
    retval = empty_totals()
    retval.update(call_totals(row))
    retval["requests"] = row.get("keys") or 0
    return retval


def report_models(
    charges: QuerySet[Charge], totals: Optional[ResourceUsageTotals] = None
) -> list[ResourceUsageLlmModel]:
    """
    Each LLM model's usage, the costliest first.

    The models' requests are those that made their calls, so a request that called two models counts in both: only
    their :data:`CALL_FIELDS` add up to the totals. The calls that no model can be named for, e.g. those of charges
    deleted once they were aggregated, are one entry, with the model
    :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.

    :param charges: The charges.
    :param totals: The report's totals; None to leave out the calls that the charges don't count.
    :returns: One entry per model, and one for the unattributed calls, if there are any.
    """
    retval = [
        ResourceUsageLlmModel(model=row["model"], **charge_only_totals(row)) for row in grouped_calls(charges, "model")
    ]
    with_unattributed(
        retval, {}, totals, CALL_FIELDS, lambda values: ResourceUsageLlmModel(model=UNATTRIBUTED, **values)
    )
    return costliest_rows(retval)


def related_rows(rows: list[tuple[Optional[str], SmarterDictType]]) -> list[ResourceUsageRelated]:
    """
    Breakdown rows of other resources, named, the costliest first.

    :param rows: Each resource's record locator, and its totals. Rows without a locator are left out: their calls
        weren't journaled, so nothing names the resource.
    :returns: One entry per resource.
    """
    locators = [locator for locator, _ in rows if locator]
    resources = resolve_resources(locators)
    retval: list[ResourceUsageRelated] = []
    for locator, totals in costliest_first(rows):
        if not locator:
            continue
        resource = resources[locator]
        retval.append(ResourceUsageRelated(kind=resource.kind, id=resource.resource_id, name=resource.name, **totals))
    return retval


def report_related(
    charges: QuerySet[Charge], column: str, totals: Optional[ResourceUsageTotals] = None
) -> list[ResourceUsageRelated]:
    """
    The usage of each Provider, or source, that took part in the charges' calls, the costliest first.

    As with :func:`report_models`, only the :data:`CALL_FIELDS` add up to the totals. The calls that no resource can
    be named for, those that weren't journaled and those of charges deleted once they were aggregated, are one entry,
    with no kind, a null id and the name :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.

    :param charges: The charges, with the column.
    :param column: :data:`PROVIDER_COLUMN` or :data:`SOURCE_COLUMN`.
    :param totals: The report's totals; None to leave out the calls that the charges don't name a resource for.
    :returns: One entry per resource, and one for the unattributed calls, if there are any.
    """
    rows = [(row[column], charge_only_totals(row)) for row in grouped_calls(charges, column)]
    retval = related_rows(rows)
    with_unattributed(
        retval,
        {},
        totals,
        CALL_FIELDS,
        lambda values: ResourceUsageRelated(kind="", id=None, name=UNATTRIBUTED, **values),
    )
    return costliest_rows(retval)


def report_tools(entries: QuerySet[SAMJournal]) -> list[ResourceUsageRelated]:
    """
    The tools that the requests' LLMs called: plugins, MCPClients, Extensions and Vectorsearches, the most used first.

    A tool's charges carry the key of the request that called it, so they are the tool charges with the entries'
    keys. Each one is a call of the tool, with the tokens of the LLM call that called it.

    :param entries: The entries.
    :returns: One entry per tool.
    """
    is_tool = Q()
    for kind in TOOL_KINDS:
        is_tool |= Q(resource_locator__startswith=f"{kind}-")
    charges = Charge.objects.filter(
        is_tool, charge_type__in=list(TOOL_CHARGE_TYPES), journal_key__in=entries.values("key")
    )
    rows = [(row["resource_locator"], charge_only_totals(row)) for row in grouped_calls(charges, "resource_locator")]
    retval = related_rows(rows)
    return retval


def report_commands(entries: QuerySet[SAMJournal]) -> list[ResourceUsageCommand]:
    """
    The requests of each journal command, the most frequent first.

    :param entries: The entries.
    :returns: One entry per thing and command.
    """
    failed = Q(status_code__gte=ERROR_STATUS)
    rows = (
        entries.values("thing", "command")
        .annotate(requests=Count("key"), errors=Count("key", filter=failed))
        .order_by("-requests", "thing", "command")
    )
    retval: list[ResourceUsageCommand] = []
    for row in rows:
        retval.append(
            ResourceUsageCommand(
                thing=row["thing"] or "", command=row["command"] or "", requests=row["requests"], errors=row["errors"]
            )
        )
    return retval


def report_statuses(entries: QuerySet[SAMJournal]) -> list[ResourceUsageStatus]:
    """
    The failed requests of each HTTP status, the most frequent first.

    :param entries: The entries.
    :returns: One entry per status of 400 or more.
    """
    failed = entries.filter(status_code__gte=ERROR_STATUS)
    rows = failed.values("status_code").annotate(requests=Count("key")).order_by("-requests", "status_code")
    retval: list[ResourceUsageStatus] = []
    for row in rows:
        retval.append(ResourceUsageStatus(status=row["status_code"], requests=row["requests"]))
    return retval


###############################################################################
# The reports
###############################################################################
def build_usage_report(
    kind: ResourceReportKind, resource: Model, user_profile: UserProfile, query: ResourceUsageQuery
) -> ResourceUsageReport:
    """
    A resource's usage report, as a user may see it.

    :param kind: The resource's kind.
    :param resource: The resource.
    :param user_profile: The user's profile.
    :param query: The report's granularity, range and filters.
    :returns: The report.
    :raises UsageQueryError: if the query can't be answered.
    """
    start, end = report_range(query.granularity, query.start, query.end, today_utc())
    first_time, after_last_time = range_bounds(start, end)
    scope = usage_scope(user_profile)
    locators = kind.locators(resource)
    entries = kind.entries(locators).filter(created_at__gte=first_time, created_at__lt=after_last_time)
    entries = visible_entries(entries, user_profile, scope)
    entries_by_user = entries_of_user(entries, query.user)
    entries_by_key = entries_of_api_key(entries, query.api_key)
    filtered_entries = entries_of_api_key(entries_by_user, query.api_key)
    charges = visible_charges(kind.charges(locators, first_time, after_last_time), user_profile, scope)
    charges_by_user = charges_of_user(charges, query.user)
    charges_by_key = charges_of_api_key(charges, query.api_key)
    filtered_charges = charges_of_api_key(charges_by_user, query.api_key)
    is_whole = scope == "all" and query.user is None and query.api_key is None
    whole_locators: Optional[list[str]] = None
    if is_whole:
        whole_locators = locators
    periods = report_periods(filtered_entries, filtered_charges, query.granularity, start, end, whole_locators)
    totals = sum_periods(periods)
    # a whole report's totals count every charge, aggregated or not; its breakdowns, the charges that are kept. Each
    # breakdown that the filters don't narrow names the rest as unattributed, so that it adds up to the totals.
    users_totals = totals if query.user is None else None
    api_keys_totals = totals if query.api_key is None else None
    breakdowns = kind.breakdowns
    report = ResourceUsageReport(
        kind=kind.kind,
        resource_id=kind.id_of(resource),
        resource_name=kind.name_of(resource),
        granularity=query.granularity,
        start=start,
        end=end,
        user=query.user,
        api_key=query.api_key,
        scope=scope,
        breakdowns=list(breakdowns),
        totals=totals,
        periods=periods,
        users=report_users(entries_by_key, charges_by_key, users_totals) if "users" in breakdowns else [],
        api_keys=report_api_keys(entries_by_user, charges_by_user, api_keys_totals) if "apiKeys" in breakdowns else [],
        accounts=report_accounts(filtered_entries, filtered_charges, totals) if "accounts" in breakdowns else [],
        models=report_models(filtered_charges, totals) if "models" in breakdowns else [],
        providers=report_related(filtered_charges, PROVIDER_COLUMN, totals) if "providers" in breakdowns else [],
        sources=report_related(filtered_charges, SOURCE_COLUMN, totals) if "sources" in breakdowns else [],
        tools=report_tools(filtered_entries) if "tools" in breakdowns else [],
        commands=report_commands(filtered_entries) if "commands" in breakdowns else [],
        statuses=report_statuses(filtered_entries) if "statuses" in breakdowns else [],
    )
    return report


def request_calls(kind: ResourceReportKind, locators: list[str], keys: list[str]) -> dict[str, SmarterDictType]:
    """
    The calls, tokens, cost and model of each of some requests: their charges to the resource.

    :param kind: The resource's kind.
    :param locators: The resource's record locators.
    :param keys: The requests' journal keys.
    :returns: Each key's :data:`CALL_FIELDS`, and ``model``, the last of its calls' models in alphabetical order.
    """
    charges = Charge.objects.filter(
        resource_locator__in=locators, charge_type__in=list(kind.charge_types), journal_key__in=keys
    )
    rows = charges.values("journal_key").annotate(model_name=Max("model"), **call_sums())
    retval: dict[str, SmarterDictType] = {}
    for row in rows:
        totals = call_totals(row)
        totals["model"] = row["model_name"] or ""
        retval[str(row["journal_key"])] = totals
    return retval


def history_entry(
    entry: SAMJournal,
    calls: dict[str, SmarterDictType],
    profiles: dict[object, SmarterDictType],
    api_keys: dict,
    targets: dict,
) -> ResourceHistoryEntry:
    """
    A request, as an entry of a history.

    :param entry: The request's journal entry.
    :param calls: The calls of the page's requests, by key: :func:`request_calls`.
    :param profiles: The profiles of the page's users, by user id.
    :param api_keys: The page's Smarter API keys, by record locator.
    :param targets: The resources that the page's requests were sent to, by record locator.
    :returns: The entry.
    """
    profile = profiles.get(entry.user_id)
    user_profile_id = profile["id"] if profile is not None else None
    username = profile["user__username"] if profile is not None else ""
    api_key = api_keys[entry.api_key_locator or None]
    target = targets.get(entry.resource_locator)
    target_kind = target.kind if target is not None else ""
    target_name = target.name if target is not None else ""
    totals = calls.get(entry.key)
    if totals is None:
        totals = empty_totals()
        totals["model"] = ""
    retval = ResourceHistoryEntry(
        id=entry.key,
        created_at=entry.created_at,  # type: ignore[arg-type]
        user_profile_id=user_profile_id,
        username=username,
        key_id=api_key.key_id,
        key_name=api_key.name,
        thing=entry.thing or "",
        command=entry.command or "",
        status=entry.status_code,
        target_kind=target_kind,
        target_name=target_name,
        model=totals["model"],
        calls=totals["calls"],
        prompt_tokens=totals["prompt_tokens"],
        completion_tokens=totals["completion_tokens"],
        total_tokens=totals["total_tokens"],
        cost=totals["cost"],
    )
    return retval


def build_history_page(
    kind: ResourceReportKind, resource: Model, user_profile: UserProfile, query: ResourceHistoryQuery
) -> ResourceHistoryPage:
    """
    A page of a resource's history, newest first, as a user may see it.

    The page reads no request or response documents: its fields are the entries' columns and the charges', so every
    page costs a few queries, however large the requests were.

    :param kind: The resource's kind.
    :param resource: The resource.
    :param user_profile: The user's profile.
    :param query: The page's cursor, size and filters.
    :returns: The page.
    :raises UsageQueryError: if the query can't be answered, e.g. an invalid cursor or API key.
    """
    scope = usage_scope(user_profile)
    locators = kind.locators(resource)
    entries = visible_entries(kind.entries(locators), user_profile, scope)
    entries = entries_of_user(entries, query.user)
    entries = entries_of_api_key(entries, query.api_key)
    if query.errors_only:
        entries = entries.filter(status_code__gte=ERROR_STATUS)
    page_rows, next_cursor = page_of(entries, query.before, query.limit)
    keys = [entry.key for entry in page_rows]
    calls = request_calls(kind, locators, keys)
    profiles = first_profiles(entry.user_id for entry in page_rows)
    api_keys = resolve_api_keys(entry.api_key_locator or None for entry in page_rows)
    targets = resolve_resources(entry.resource_locator for entry in page_rows)
    history_entries: list[ResourceHistoryEntry] = []
    for entry in page_rows:
        history_entries.append(history_entry(entry, calls, profiles, api_keys, targets))
    page = ResourceHistoryPage(
        kind=kind.kind,
        resource_id=kind.id_of(resource),
        resource_name=kind.name_of(resource),
        scope=scope,
        entries=history_entries,
        next_cursor=next_cursor,
    )
    return page


###############################################################################
# The summary of every resource of a kind
###############################################################################
def scoped_charges(
    kind: ResourceReportKind, locators: list[str], user_profile: UserProfile, scope: UsageScope, **times: datetime
) -> QuerySet[Charge]:
    """
    Resources' own charges that a user may see, without the columns that only breakdowns need.

    :param kind: The resources' kind.
    :param locators: Their record locators.
    :param user_profile: The user's profile.
    :param scope: The user's scope.
    :param times: ``created_at`` filters, e.g. ``created_at__gte``.
    :returns: The charges; for a scope other than ``all``, with the user and account columns that filter them.
    """
    charges = Charge.objects.filter(resource_locator__in=locators, charge_type__in=list(kind.charge_types), **times)
    if scope == "all":
        return charges
    annotated = annotate_siblings(charges)
    retval = visible_charges(annotated, user_profile, scope)
    return retval


def summary_requests(
    kind: ResourceReportKind,
    locators: list[str],
    charges: QuerySet[Charge],
    entries: QuerySet[SAMJournal],
) -> dict[str, tuple[int, int]]:
    """
    The requests and errors of each record locator over the summary's range.

    :param kind: The resources' kind.
    :param locators: Their record locators.
    :param charges: Their visible charges of the range.
    :param entries: The visible journal entries of the range.
    :returns: Each locator's requests and errors.
    """
    retval: dict[str, tuple[int, int]] = {}
    if not kind.is_tool:
        condition = {f"{kind.entry_column}__in": locators}
        for locator, counts in entry_counts(entries.filter(**condition), kind.entry_column).items():
            retval[str(locator)] = counts
        return retval
    # a tool's requests are the entries whose keys its charges carry.
    failed = SAMJournal.objects.filter(key=OuterRef("journal_key"), status_code__gte=ERROR_STATUS)
    visible_keys = entries.values("key")
    rows = (
        charges.filter(journal_key__in=visible_keys)
        .annotate(failed=Exists(failed))
        .values("resource_locator")
        .annotate(
            requests=Count("journal_key", distinct=True),
            errors=Count("journal_key", distinct=True, filter=Q(failed=True)),
        )
    )
    for row in rows:
        retval[row["resource_locator"]] = (row["requests"], row["errors"])
    return retval


def summary_calls(
    locators: list[str], charges: QuerySet[Charge], scope: UsageScope, start: date, end: date
) -> dict[str, SmarterDictType]:
    """
    The calls, tokens and cost of each record locator over the summary's range.

    :param locators: The record locators.
    :param charges: Their visible charges of the range.
    :param scope: The user's scope: a superuser's counts every charge, aggregated or not.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: Each locator's :data:`CALL_FIELDS`.
    """
    retval: dict[str, SmarterDictType] = {}
    for row in grouped_calls(charges, "resource_locator"):
        retval[row["resource_locator"]] = call_totals(row)
    if scope != "all":
        return retval
    first_time, _ = range_bounds(start, end)
    actuals = get_daily_actuals(locators, first_time)
    for locator, days in actuals.items():
        totals = retval.get(locator, {"unpriced_calls": 0})
        whole: SmarterDictType = {
            "calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cost": 0.0,
            "unpriced_calls": totals["unpriced_calls"],
        }
        for day, day_actuals in days.items():
            if day > end:
                continue
            whole["calls"] += day_actuals.records
            whole["prompt_tokens"] += day_actuals.prompt_tokens
            whole["completion_tokens"] += day_actuals.completion_tokens
            whole["total_tokens"] += day_actuals.total_tokens
            whole["cost"] += float(day_actuals.total_cost)
        retval[locator] = whole
    return retval


def summary_last_used(
    kind: ResourceReportKind, locators: list[str], user_profile: UserProfile, scope: UsageScope
) -> dict[str, datetime]:
    """
    When each record locator was last used, over all time, as the user may see it.

    :param kind: The resources' kind.
    :param locators: Their record locators.
    :param user_profile: The user's profile.
    :param scope: The user's scope.
    :returns: Each used locator's last use.
    """
    retval: dict[str, datetime] = {}
    if kind.is_tool:
        charges = scoped_charges(kind, locators, user_profile, scope)
        rows = charges.values("resource_locator").annotate(last=Max("created_at"))
        for row in rows:
            retval[row["resource_locator"]] = row["last"]
        return retval
    condition = {f"{kind.entry_column}__in": locators}
    requests = SAMJournal.objects.filter(**condition).exclude(thing__in=CLI_PROMPT_THINGS)
    entries = visible_entries(requests, user_profile, scope)
    rows = entries.values(kind.entry_column).annotate(last=Max("created_at"))
    for row in rows:
        retval[row[kind.entry_column]] = row["last"]
    return retval


def latest(times: Iterable[Optional[datetime]]) -> Optional[datetime]:
    """
    The latest of some times.

    :param times: The times; None is skipped.
    :returns: The latest, or None if there is none.
    """
    retval: Optional[datetime] = None
    for value in times:
        if value is None:
            continue
        if retval is None or value > retval:
            retval = value
    return retval


def build_summary(
    kind: ResourceReportKind, user_profile: UserProfile, query: ResourceSummaryQuery
) -> ResourceUsageSummary:
    """
    The usage of every resource of a kind that a user may read, as they may see it.

    :param kind: The kind.
    :param user_profile: The user's profile.
    :param query: The summary's range.
    :returns: The summary: a row per resource, the costliest first, then the most used, then by name.
    :raises UsageQueryError: if the query can't be answered.
    """
    start, end = report_range(query.granularity, query.start, query.end, today_utc())
    first_time, after_last_time = range_bounds(start, end)
    scope = usage_scope(user_profile)
    resources = list(kind.readable(user_profile))
    locators_of: dict[str, list[str]] = {}
    all_locators: list[str] = []
    for resource in resources:
        resource_locators = kind.locators(resource)
        locators_of[kind.id_of(resource)] = resource_locators
        all_locators.extend(resource_locators)
    times = {"created_at__gte": first_time, "created_at__lt": after_last_time}
    charges = scoped_charges(kind, all_locators, user_profile, scope, **times)
    requests = SAMJournal.objects.filter(**times).exclude(thing__in=CLI_PROMPT_THINGS)
    entries = visible_entries(requests, user_profile, scope)
    request_counts = summary_requests(kind, all_locators, charges, entries)
    calls = summary_calls(all_locators, charges, scope, start, end)
    last_used = summary_last_used(kind, all_locators, user_profile, scope)
    rows: list[ResourceSummaryRow] = []
    summary_totals = ResourceUsageTotals()
    for resource in resources:
        resource_locators = locators_of[kind.id_of(resource)]
        totals = empty_totals()
        for locator in resource_locators:
            request_count, error_count = request_counts.get(locator, (0, 0))
            totals["requests"] += request_count
            totals["errors"] += error_count
            locator_calls = calls.get(locator, {})
            for name in CALL_FIELDS:
                totals[name] += locator_calls.get(name, 0)
        resource_last_used = latest(last_used.get(locator) for locator in resource_locators)
        row = ResourceSummaryRow(
            resource_id=kind.id_of(resource), name=kind.name_of(resource), last_used_at=resource_last_used, **totals
        )
        rows.append(row)
        summary_totals.requests += row.requests
        summary_totals.errors += row.errors
        add_calls(summary_totals, row.model_dump(by_alias=False))
    rows.sort(key=lambda row: (-row.cost, -row.requests, -row.calls, row.name.lower()))
    summary = ResourceUsageSummary(
        kind=kind.kind, start=start, end=end, scope=scope, totals=summary_totals, resources=rows
    )
    return summary


__all__ = [
    "CALL_FIELDS",
    "CLI_PROMPT_THINGS",
    "PROVIDER_COLUMN",
    "SOURCE_COLUMN",
    "TOOL_CHARGE_TYPES",
    "TOTALS_FIELDS",
    "UNATTRIBUTED_USERNAME",
    "ResourceReportKind",
    "ToolReportKind",
    "build_history_page",
    "build_summary",
    "build_usage_report",
    "calls_by_user",
    "call_sums",
    "call_totals",
    "costliest_first",
    "grouped_calls",
    "merged",
    "costliest_rows",
    "report_accounts",
    "report_api_keys",
    "report_commands",
    "report_models",
    "report_periods",
    "report_related",
    "report_statuses",
    "report_tools",
    "report_users",
    "sum_periods",
]
