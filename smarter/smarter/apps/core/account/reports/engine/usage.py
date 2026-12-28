"""
The usage reports: how the engine builds a resource's usage, history and summary from data that Smarter already keeps.

Smarter records nothing specifically for these reports. They combine two sources:

- **Journal entries** (:class:`~smarter.apps.core.journal.models.SAMJournal`) are the requests. Each entry records who
  sent the request, with which Smarter API key, to which resource, and whether it failed.
- **Charges** (:mod:`smarter.apps.core.account.reports.charges`) are the calls, with their tokens and cost. Each LLM
  call, including a Guardrail's, is charged to every resource that it used. Each call of a tool is charged to the tool,
  with the tokens of the LLM call that called it. A charge has the key of its request's journal entry, through which a
  report finds the user, the account, the API key, the Provider, and the LLMClient, Proxy or Guardrail of each call.

**What it provides**

- **The declaration of a kind**: :class:`ResourceReportKind`, and :class:`ToolReportKind` for tools. A kind states which
  charges and journal entries belong to a resource, who may read the resource, and which breakdowns apply to it. Each
  app declares its kind in its own ``reports`` package.
- **The usage report**: :func:`build_usage_report` returns the usage of one resource by day, week, month or year, with
  breakdowns by user, API key, account, model, and so on.
- **The history**: :func:`build_history_page` returns one resource's requests, newest first, a page at a time.
- **The summary**: :func:`build_summary` returns the usage of every resource of a kind that the user may read, including
  those that were never used.

**How it works**

For example, a superuser opens the usage report of an LLMClient for May 2033, by day:

1. :class:`~smarter.apps.core.account.reports.engine.views.ResourceUsageViewBase` calls :func:`build_usage_report` with
   the LLMClient and its kind.
2. The kind's :meth:`~ResourceReportKind.entries` and :meth:`~ResourceReportKind.charges` return the requests and the
   calls of the LLMClient, which are then restricted to those that the user may see.
3. :func:`report_periods` counts the requests and sums the calls of each day, and :func:`sum_periods` adds up the days.
4. The ``report_*`` functions build the breakdowns that apply to the kind.

**Rules**

- **Who sees what.** A superuser sees all requests, an account's administrator sees those of the account, and everyone
  else sees only their own (:func:`~smarter.apps.core.account.reports.scope.usage_scope`).
- **What the totals include.** In a superuser's report without filters, the calls, tokens and cost include every charge
  that the resource ever had, as budgets do, because they are also read from
  :class:`~smarter.apps.core.account.models.AggregatedCharges`. All other figures include only the requests that are
  still in the journal, which keeps them for ``smarter_settings.platform_journal_retention_months``. The breakdowns show
  the difference as :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.
- **Periods** are in UTC, and a week starts on Monday (:mod:`smarter.lib.reports.periods`).

The reports are built on demand, when a user opens them in the web console. Smarter doesn't distribute them on a
schedule.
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

from smarter.apps.core.account.models import Account, Charge, ChargeTypes, UserProfile
from smarter.apps.core.account.models.charge import get_daily_actuals
from smarter.apps.core.account.reports.charges import (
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
from smarter.apps.core.account.reports.entries import (
    ERROR_STATUS,
    entries_of_api_key,
    entries_of_user,
    entry_account_counts,
    entry_counts,
    entry_sums,
    first_profiles,
    page_of,
    visible_entries,
)
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.journal.enum import SmarterJournalThings
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.platform.app_config import all_tool_locator_prefixes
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
from smarter.lib.typing import SmarterDictType

from .resources import resolve_resources

Key = TypeVar("Key", bound=Hashable)
Row = TypeVar("Row", bound=ResourceUsageTotals)

PROVIDER_COLUMN = "provider_locator"
"""The column that holds the record locator of the Provider that answered a charge's LLM call."""

SOURCE_COLUMN = "source_locator"
"""The column that holds the record locator of the LLMClient, Proxy or Guardrail that made a charge's call."""

UNATTRIBUTED_USERNAME = UNATTRIBUTED
"""The username under which the ``users`` breakdown lists the requests and calls whose user is unknown."""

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
"""
The things of the journal entries that the cli writes for its own prompts, which name the LLMClient that was prompted.

The LLMClient writes an entry for the same prompt, whose thing is ``LLMClient``. The reports count that one.
"""


class ResourceReportKind:
    """
    The declaration of a kind of resource to the report engine: what counts as its usage, and who may read it.

    An app creates one subclass for its kind of resource, and passes an instance to the engine's views. The subclass
    must set :attr:`kind` and :attr:`model`. The defaults suit a resource that makes LLM calls, such as an LLMClient:

    - **Its charges** are the completion charges to its record locator, one for each LLM call.
    - **Its requests** are the journal entries that were sent to it (``SAMJournal.resource_locator``).
    - **Its readers** are the users for whom the model's manager returns it.

    A subclass overrides :meth:`locators`, :meth:`source_column`, :meth:`readable` or the attributes where its kind
    differs. For example, a Smarter API key sets :attr:`lookup_field`, because its URL contains the ``key_id``. The
    kinds of tools derive from :class:`ToolReportKind` instead.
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
    """The column of a journal entry that identifies the resource.

    It isn't used for tools.
    """

    is_tool: bool = False
    """
    Whether the resource is a tool.

    The calls of a tool are counted from its charges, and its requests are those of its callers.
    """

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
        Return the resources of the kind that a user may read, and therefore report on.

        :param user_profile: The user's profile.
        :returns: Every resource for a superuser, otherwise those that ``with_read_permission_for()`` of the model's
            manager returns for the user.
        """
        manager = self.model.objects  # type: ignore[attr-defined]
        user = user_profile.user
        if user.is_superuser:
            return manager.all()
        retval = manager.with_read_permission_for(user)  # pyright: ignore[reportAttributeAccessIssue]
        return retval

    def id_of(self, resource: Model) -> str:
        """
        Return the identifier of a resource in the URLs of its reports, which is the value of :attr:`lookup_field`.

        :param resource: The resource.
        :returns: The identifier, as a string.
        """
        retval = str(getattr(resource, self.lookup_field))
        return retval

    def name_of(self, resource: Model) -> str:
        """
        Return the name that the reports display for a resource.

        :param resource: The resource.
        :returns: The resource's ``name``, or an empty string if it has none.
        """
        retval = str(getattr(resource, "name", ""))
        return retval

    def locators(self, resource: Model) -> list[str]:
        """
        Return the record locators whose charges and journal entries belong to a resource.

        :param resource: The resource.
        :returns: By default, only the resource's own record locator.
        """
        retval = [resource.record_locator]  # type: ignore[attr-defined]
        return retval

    def source_column(self) -> Optional[BaseExpression]:
        """
        Return the expression that identifies the source of a charge's call, for the ``sources`` breakdown.

        :returns: By default, the record locator of the Guardrail that made the call, or otherwise that of the LLMClient
            or Proxy that received the request. None disables the column.
        """
        retval = Coalesce(
            call_sibling_locator("guardrail"),
            call_sibling_locator("llmclient", "proxy"),
            output_field=CharField(),
        )
        return retval

    def charges(self, locators: list[str], first_time: datetime, after_last_time: datetime) -> QuerySet[Charge]:
        """
        Return a resource's charges within a period of time, with the columns by which the breakdowns group them.

        :param locators: The resource's record locators.
        :param first_time: The start of the period, inclusive.
        :param after_last_time: The end of the period, exclusive.
        :returns: The charges, with the columns of :func:`~smarter.apps.core.account.reports.charges.annotate_siblings`,
            :data:`PROVIDER_COLUMN` and :data:`SOURCE_COLUMN`.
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
        Return a resource's requests, for all time.

        :param locators: The resource's record locators.
        :returns: The journal entries of the requests that were sent to the resource. For a tool, they are the entries
            of the requests whose LLM called it.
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
    The base class of the kinds that an LLM calls as a tool, such as a plugin, an MCPClient or an Extension.

    Users don't send requests to a tool. An LLM calls it while it answers a request to an LLMClient or a Proxy, so a
    tool's usage is counted differently:

    - **Its charges** are the calls of the tool. Each has the tokens of the LLM call that called the tool.
    - **Its requests** are the journal entries of the requests in which it was called, which are found by the journal
      key of its charges.
    - **Its sources** are the LLMClients and Proxies that received those requests.

    A subclass sets :attr:`~ResourceReportKind.kind`, :attr:`~ResourceReportKind.model`, and the types of charge that
    count as calls. The ``tools`` and ``commands`` breakdowns don't apply to a tool.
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
        """
        Return the expression that identifies the LLMClient or Proxy whose LLM called the tool.

        :returns: The record locator's subquery.
        """
        retval = call_sibling_locator("llmclient", "proxy")
        return retval


###############################################################################
# Sums
###############################################################################
def call_sums() -> SmarterDictType:
    """
    Return the aggregates that sum a set of charges, counting each charge as one call.

    :returns: The keyword arguments for ``aggregate()`` or ``annotate()``: ``calls``, ``keys``, the number of requests
        that made the calls, ``prompt_token_sum``, ``completion_token_sum``, ``token_sum``, ``cost_sum``, and
        ``unpriced_calls``, which counts the charges that have tokens but no cost.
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
    Convert a row of :func:`call_sums` into the fields of a report's totals, with zero for the sum of an empty set.

    :param row: The row.
    :returns: The :data:`CALL_FIELDS`, with the cost in USD as a float.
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
    Group charges by the values of a column, and sum each group.

    :param charges: The charges.
    :param column: The column, e.g. :data:`~smarter.apps.core.account.reports.charges.USER_COLUMN` or ``model``.
    :returns: One row for each value, with the column and :func:`call_sums`, in order of the value.
    """
    rows = charges.values(column).annotate(**call_sums()).order_by(column)
    retval = [dict(row) for row in rows]
    return retval


def empty_totals() -> SmarterDictType:
    """
    Return totals in which every field is zero.

    :returns: The :data:`TOTALS_FIELDS`.
    """
    retval: SmarterDictType = {}
    for name in TOTALS_FIELDS:
        retval[name] = 0
    retval["cost"] = 0.0
    return retval


def merged(counts: Mapping[Key, tuple[int, int]], calls: Mapping[Key, SmarterDictType]) -> dict[Key, SmarterDictType]:
    """
    Combine the requests and errors of each value, from journal entries, with its calls, tokens and cost, from charges.

    :param counts: The number of requests and the number of errors, by value.
    :param calls: The :func:`call_totals`, by value.
    :returns: The :data:`TOTALS_FIELDS`, by value, for each value that occurs in either argument.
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
    Add totals to those of a value, field by field, in place.

    :param totals: The totals of each value, which this modifies.
    :param key: The value whose totals to increase.
    :param more: The totals to add. A missing field counts as zero.
    """
    current = totals[key]
    for name in TOTALS_FIELDS:
        current[name] = current[name] + more.get(name, 0)  # type: ignore[operator]


def costliest_first(rows: Iterable[tuple[Key, SmarterDictType]]) -> list[tuple[Key, SmarterDictType]]:
    """
    Sort the rows of a breakdown by descending cost, then requests, calls and tokens.

    :param rows: The rows, each a value and its totals.
    :returns: The sorted rows.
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
    Return a period without usage for each period of a range.

    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The periods, oldest first, by their first day. The first and last periods may extend beyond the range.
    """
    retval: dict[date, ResourceUsagePeriod] = {}
    for first_day in period_starts(granularity, start, end):
        last_day = next_period_start(granularity, first_day) - timedelta(days=1)
        retval[first_day] = ResourceUsagePeriod(start=first_day, end=last_day)
    return retval


def add_calls(period: ResourceUsageTotals, totals: Mapping[str, object]) -> None:
    """
    Add calls, tokens and cost to a period or to totals, in place.

    :param period: The period or totals, which this modifies.
    :param totals: The :data:`CALL_FIELDS` to add. A missing field counts as zero.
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
    Return the usage of each period of a range, including the periods without usage.

    :param entries: The journal entries of the range.
    :param charges: The charges of the range.
    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :param whole_locators: The resource's record locators, in order to count the calls, tokens and cost of every charge
        that the resource ever had in the range, instead of only those of ``charges``. None for a report that is
        filtered or restricted to a scope.
    :returns: The periods, oldest first.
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
    Add the calls, tokens and cost of every charge of the given resources to the periods of a range, in place.

    The charges include those that were deleted after they were aggregated.

    :param by_start: The periods, by their first day, which this modifies.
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
    Return the totals of a range's periods.

    :param periods: The periods.
    :returns: The sums of the periods' fields.
    """
    retval = ResourceUsageTotals()
    for period in periods:
        retval.requests += period.requests
        retval.errors += period.errors
        add_calls(retval, period.model_dump(by_alias=False))
    return retval


def costliest_rows(rows: list[Row]) -> list[Row]:
    """
    Sort the rows of a breakdown by descending cost, then requests, calls and tokens.

    :param rows: The rows.
    :returns: The sorted rows.
    """
    retval = sorted(rows, key=lambda row: (-row.cost, -row.requests, -row.calls, -row.total_tokens))
    return retval


###############################################################################
# Breakdowns
###############################################################################
def calls_by_user(charges: QuerySet[Charge]) -> dict[object, SmarterDictType]:
    """
    Return the calls, tokens and cost of each user that charges name.

    :param charges: The charges, with :data:`~smarter.apps.core.account.reports.charges.USER_COLUMN`.
    :returns: The :func:`call_totals`, by user id. The key None contains the charges without a user, and those of
        deleted users.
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
    Return the usage of each user, the highest cost first, including the usage that cannot be attributed to a user.

    One entry, with a null id and the username :data:`UNATTRIBUTED_USERNAME`, contains the requests of anonymous
    callers, the calls of requests that were not journaled, and the usage of deleted users. A superuser's report without
    filters counts every charge, including those that were deleted after they were aggregated, so its totals can exceed
    the sum of its users. The same entry contains the difference, so that the users always add up to the totals.

    :param entries: The journal entries.
    :param charges: The charges.
    :param totals: The report's totals, or None if the users don't have to add up to them, because the report is
        filtered by user.
    :returns: One entry for each user, and one for the unattributed usage, if there is any.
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
    Return the usage of each Smarter API key, the highest cost first.

    One entry, with a null key id and the name :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`, contains the
    requests without an API key, and the part of the totals that cannot be attributed to one.

    :param entries: The journal entries.
    :param charges: The charges.
    :param totals: The report's totals, or None if the keys don't have to add up to them, because the report is filtered
        by API key.
    :returns: One entry for each API key, and one for the unattributed usage, if there is any.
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
    Return the usage of each account, the highest cost first.

    A request belongs to the account of its Smarter API key, or to that of its user if it has none
    (:func:`~smarter.apps.core.account.reports.entries.entry_account_counts`). One entry, with a null id, an empty
    account number and the name :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`, contains the usage without an
    account, that of deleted accounts, and the part of the totals that cannot be attributed to an account.

    :param entries: The journal entries.
    :param charges: The charges.
    :param totals: The report's totals, or None to omit the usage that is missing from the entries and charges.
    :returns: One entry for each account, and one for the unattributed usage, if there is any.
    """
    counts = entry_account_counts(entries)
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
    Return the totals of a row whose breakdown is based only on charges, such as the breakdown by model.

    :param row: A row of :func:`call_sums`.
    :returns: The :data:`TOTALS_FIELDS`. The requests are those that made the calls, and the errors are zero.
    """
    retval = empty_totals()
    retval.update(call_totals(row))
    retval["requests"] = row.get("keys") or 0
    return retval


def report_models(
    charges: QuerySet[Charge], totals: Optional[ResourceUsageTotals] = None
) -> list[ResourceUsageLlmModel]:
    """
    Return the usage of each LLM model, the highest cost first.

    A model's requests are those that called it. A request that called two models counts for both, so only the
    :data:`CALL_FIELDS` add up to the totals. One entry, with the model
    :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`, contains the calls whose model is unknown, such as those whose
    charges were deleted after they were aggregated.

    :param charges: The charges.
    :param totals: The report's totals, or None to omit the calls that are missing from the charges.
    :returns: One entry for each model, and one for the unattributed calls, if there are any.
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
    Convert the totals of resources into the rows of a breakdown, with the resources' names, the highest cost first.

    :param rows: The record locator and the totals of each resource. A row without a record locator is omitted, because
        its calls were not journaled and the resource is unknown.
    :returns: One row for each resource.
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
    Return the usage of each Provider, or each source, that took part in the charges' calls, the highest cost first.

    As in :func:`report_models`, only the :data:`CALL_FIELDS` add up to the totals. One entry, with an empty kind, a
    null id and the name :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`, contains the calls whose resource is
    unknown, because they were not journaled or their charges were deleted after they were aggregated.

    :param charges: The charges, with the column.
    :param column: The column that identifies the resource: :data:`PROVIDER_COLUMN` or :data:`SOURCE_COLUMN`.
    :param totals: The report's totals, or None to omit the calls whose resource is unknown.
    :returns: One entry for each resource, and one for the unattributed calls, if there are any.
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
    Return the usage of each tool that the LLM called while it answered the requests, the highest cost first.

    The tools are plugins, MCPClients, Extensions and Vectorsearches. The charge of a tool has the journal key of the
    request in which it was called, so the function finds the tools by the entries' keys. Each charge is one call of the
    tool, with the tokens of the LLM call that called it.

    :param entries: The journal entries.
    :returns: One entry for each tool.
    """
    is_tool = Q()
    for prefix in all_tool_locator_prefixes():
        is_tool |= Q(resource_locator__startswith=f"{prefix}-")
    charges = Charge.objects.filter(
        is_tool, charge_type__in=list(TOOL_CHARGE_TYPES), journal_key__in=entries.values("key")
    )
    rows = [(row["resource_locator"], charge_only_totals(row)) for row in grouped_calls(charges, "resource_locator")]
    retval = related_rows(rows)
    return retval


def report_commands(entries: QuerySet[SAMJournal]) -> list[ResourceUsageCommand]:
    """
    Count the requests and the errors of each journal command, the most frequent first.

    :param entries: The journal entries.
    :returns: One entry for each combination of thing and command.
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
    Count the failed requests by HTTP status, the most frequent first.

    :param entries: The journal entries.
    :returns: One entry for each status of 400 or higher.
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
    Build the usage report of a resource, restricted to what the user may see.

    :param kind: The resource's kind.
    :param resource: The resource, which the caller has checked that the user may read.
    :param user_profile: The user's profile.
    :param query: The report's granularity, range and filters.
    :returns: The report. The breakdowns that don't apply to the kind are empty.
    :raises UsageQueryError: If the query is valid, but the report cannot be built for it.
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
    Return the calls, tokens, cost and model of each request, from its charges to a resource.

    :param kind: The resource's kind.
    :param locators: The resource's record locators.
    :param keys: The requests' journal keys.
    :returns: The :data:`CALL_FIELDS` and ``model``, by journal key. If a request called several models, ``model`` is
        the last in alphabetical order.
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
    Convert a request into an entry of a resource's history.

    :param entry: The request's journal entry.
    :param calls: The calls of the page's requests, by journal key, from :func:`request_calls`.
    :param profiles: The profiles of the page's users, by user id.
    :param api_keys: The page's Smarter API keys, by record locator.
    :param targets: The resources to which the page's requests were sent, by record locator.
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
    Build a page of a resource's history, newest first, restricted to what the user may see.

    The function doesn't read the requests' or responses' documents, only columns of the journal entries and charges. A
    page therefore takes the same few queries, however large the requests were.

    :param kind: The resource's kind.
    :param resource: The resource, which the caller has checked that the user may read.
    :param user_profile: The user's profile.
    :param query: The page's cursor, size and filters.
    :returns: The page.
    :raises UsageQueryError: If the query contains an invalid cursor or API key.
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
    Return the charges of the given resources that a user may see, without the columns that only breakdowns need.

    :param kind: The resources' kind.
    :param locators: The resources' record locators.
    :param user_profile: The user's profile.
    :param scope: The user's scope.
    :param times: Filters of ``created_at``, such as ``created_at__gte``.
    :returns: The charges. For a scope other than ``all``, they have the columns of
        :func:`~smarter.apps.core.account.reports.charges.annotate_siblings`.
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
    Count the requests and the errors of each resource in the range of a summary.

    :param kind: The resources' kind.
    :param locators: The resources' record locators.
    :param charges: The resources' charges in the range that the user may see.
    :param entries: The journal entries in the range that the user may see.
    :returns: The number of requests and the number of errors, by record locator. A resource without requests is
        omitted.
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
    Return the calls, tokens and cost of each resource in the range of a summary.

    :param locators: The resources' record locators.
    :param charges: The resources' charges in the range that the user may see.
    :param scope: The user's scope. For ``all``, the figures include every charge, whether or not it has been
        aggregated.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The :data:`CALL_FIELDS`, by record locator.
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
    Return the time at which each resource was last used, among the usage that the user may see.

    :param kind: The resources' kind.
    :param locators: The resources' record locators.
    :param user_profile: The user's profile.
    :param scope: The user's scope.
    :returns: The time of the last use, by record locator. A resource that was never used is omitted.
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
    Return the latest of the given times.

    :param times: The times. None is ignored.
    :returns: The latest time, or None if there is none.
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
    Build the summary of every resource of a kind that a user may read, restricted to the usage that the user may see.

    :param kind: The kind.
    :param user_profile: The user's profile.
    :param query: The summary's granularity and range.
    :returns: The summary, with one row for each resource, sorted by descending cost, requests and calls, and then by
        name.
    :raises UsageQueryError: If the query is valid, but the summary cannot be built for it.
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
