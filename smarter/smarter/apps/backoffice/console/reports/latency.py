"""
The latency report: how long requests to Smarter took.

:func:`build_latency_report` reports the typical request of a range of days, the median, and its slow end, the 95th and
99th percentiles, by period, resource, command and LLM, with the slowest requests of all.

A request's time is its journal entry's ``duration_ms`` (:class:`~smarter.apps.core.journal.models.SAMJournal`): until
its response was ready, or, for a Proxy's, until the provider's response ended. So:

- the journal is written only while the ``ENABLE_JOURNAL`` switch is on, and kept for
  ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months;
- an entry from before the time was recorded has none: it is counted as ``untimed``, and is in no percentile.

Prompts and commands are separate reports, because an LLM takes seconds and a command milliseconds. The percentiles are
of the requests that succeeded: a refused one is answered at once, and would make a failing service look fast. The
slowest requests include those that failed, e.g. a provider's timeout.

A percentile is the nearest-rank one: the time of the request that stands at that rank. The database ranks the requests,
with window functions, so that only the ranked rows are read.

Who sees which requests follows :func:`~smarter.apps.core.account.reports.scope.usage_scope`. The report has names,
counts and times, never what a user, or an LLM, wrote.
"""

from datetime import date
from typing import Optional

from django.db.models import Count, F, OuterRef, Q, QuerySet, Subquery, Value, Window
from django.db.models.functions import Coalesce, RowNumber

from smarter.apps.core.account.api.web.reports.contract import (
    MAX_SLOWEST_REQUESTS,
    LatencyCommand,
    LatencyKind,
    LatencyModel,
    LatencyPeriod,
    LatencyQuery,
    LatencyReport,
    LatencyResource,
    LatencyTimes,
    SlowRequest,
)
from smarter.apps.core.account.models import Charge, ChargeTypes, UserProfile
from smarter.apps.core.account.reports.engine.resources import (
    ResolvedResource,
    resolve_resources,
)
from smarter.apps.core.account.reports.entries import (
    IS_FAILED,
    IS_OWN_REQUEST,
    IS_PROMPT,
    earliest_day,
    first_profiles,
    journal_range,
    visible_entries,
)
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.journal.models import SAMJournal
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active
from smarter.lib.reports.contract import Granularity
from smarter.lib.reports.periods import (
    TRUNCATE,
    as_date,
    period_starts,
    range_bounds,
    today_utc,
)
from smarter.lib.typing import SmarterDictType

PERCENTILES: dict[str, int] = {"median_ms": 50, "p95_ms": 95, "p99_ms": 99}
"""The percentiles of :class:`~smarter.apps.core.account.api.web.reports.contract.LatencyTimes`, by their field."""

PROVIDER_PREFIX = "provider-"
"""What a Provider's record locator starts with."""

IS_TIMED = Q(duration_ms__isnull=False)
"""The condition of the requests whose time was recorded."""

Group = tuple[object, ...]
"""A group's value of each of the columns that the requests are grouped by; empty for all of the requests."""


###############################################################################
# The requests
###############################################################################
def request_charge(column: str, only_providers: bool = False) -> Coalesce:
    """
    Return a database expression for a column of the first LLM call that a request was charged for.

    :param column: The charge's column, e.g. ``model``.
    :param only_providers: Whether to read the charge of the Provider that answered, not the first of any resource.
    :returns: An expression for ``annotate()``, empty if the request was charged for no LLM call.
    """
    charges = Charge.objects.filter(
        journal_key=OuterRef("key"), charge_type=ChargeTypes.PROMPT_COMPLETION.value  # type: ignore[misc]
    )
    if only_providers:
        charges = charges.filter(resource_locator__startswith=PROVIDER_PREFIX)
    first_value = charges.order_by("id").values(column)[:1]
    retval = Coalesce(Subquery(first_value), Value(""))
    return retval


def entries_of_kind(entries: QuerySet[SAMJournal], kind: LatencyKind) -> QuerySet[SAMJournal]:
    """
    Only the prompts, or only the other requests.

    :param entries: The entries.
    :param kind: Which to keep.
    :returns: The entries. Those of one request that is journaled more than once, e.g. a cli's prompt, count once.
    """
    own = entries.filter(IS_OWN_REQUEST)
    if kind == "prompts":
        return own.filter(IS_PROMPT)
    return own.exclude(IS_PROMPT)


###############################################################################
# Their times
###############################################################################
def nearest_rank(percentile: int, size: int) -> int:
    """
    Return the rank of a percentile among some requests, the fastest being the first.

    :param percentile: The percentile, e.g. 95.
    :param size: How many requests there are.
    :returns: The rank, from 1 to ``size``: the smallest with at least the percentile's share at or below it.
    """
    retval = (percentile * size + 99) // 100
    return retval


def percentile_rows(entries: QuerySet[SAMJournal], columns: tuple[str, ...]) -> list[SmarterDictType]:
    """
    Return the requests that stand at the ranks of :data:`PERCENTILES` in each group.

    :param entries: The entries.
    :param columns: What the requests are grouped by, or empty for one group.
    :returns: A row per request, with the columns, its ``duration_ms``, its ``position`` and its group's ``size``.
    """
    partition = [F(column) for column in columns] or None
    by_time = [F("duration_ms").asc(), F("key").asc()]
    timed = entries.filter(IS_TIMED).exclude(IS_FAILED)
    ranked = timed.annotate(
        position=Window(RowNumber(), partition_by=partition, order_by=by_time),
        size=Window(Count("key"), partition_by=partition),
    )
    at_a_rank = Q()
    for percentile in PERCENTILES.values():
        # nearest_rank(), in whole numbers: the one position whose share reaches the percentile.
        share = F("size") * percentile
        at_a_rank |= Q(position__gte=share / 100.0, position__lt=share / 100.0 + 1)
    rows = ranked.filter(at_a_rank).values(*columns, "duration_ms", "position", "size")
    retval: list[SmarterDictType] = [dict(row) for row in rows]
    return retval


def latency_by(entries: QuerySet[SAMJournal], *columns: str) -> dict[Group, SmarterDictType]:
    """
    Return how long the requests of each group took.

    :param entries: The entries.
    :param columns: What the requests are grouped by, or none for one group of all of them.
    :returns: The fields of :class:`~smarter.apps.core.account.api.web.reports.contract.LatencyTimes` of each group.
    """
    counts = {
        "requests": Count("key"),
        "errors": Count("key", filter=IS_FAILED),
        "untimed": Count("key", filter=~IS_FAILED & ~IS_TIMED),
    }
    retval: dict[Group, SmarterDictType] = {}
    if columns:
        # order_by() drops any order that the grouping would otherwise include.
        for row in entries.values(*columns).annotate(**counts).order_by():
            group = tuple(row[column] for column in columns)
            retval[group] = {name: row[name] for name in counts}
    else:
        retval[()] = entries.aggregate(**counts)
    for row in percentile_rows(entries, columns):
        group = tuple(row[column] for column in columns)
        for name, percentile in PERCENTILES.items():
            if row["position"] == nearest_rank(percentile, row["size"]):
                retval[group][name] = row["duration_ms"]
    return retval


def slowest_first(times: LatencyTimes) -> tuple[int, int]:
    """
    Return the sort key that puts the slowest rows of a breakdown first.

    :param times: The row.
    :returns: The negated 95th percentile, then the negated number of requests. A row without a percentile sorts last.
    """
    p95 = times.p95_ms
    if p95 is None:
        p95 = -1
    retval = (-p95, -times.requests)
    return retval


###############################################################################
# The report's parts
###############################################################################
def period_times(entries: QuerySet[SAMJournal], granularity: Granularity, starts: list[date]) -> list[LatencyPeriod]:
    """
    Return how long the requests of each period took.

    :param entries: The entries.
    :param granularity: The periods' length.
    :param starts: The first day of every period of the range, oldest first.
    :returns: A row per period.
    """
    truncate = TRUNCATE[granularity]
    rows = latency_by(entries.annotate(period=truncate("created_at")), "period")
    by_start = {as_date(period): times for (period,), times in rows.items()}  # type: ignore[arg-type]
    retval = [LatencyPeriod(start=start, **by_start.get(start, {})) for start in starts]
    return retval


def resource_times(entries: QuerySet[SAMJournal]) -> list[LatencyResource]:
    """
    Return how long the requests to each resource took.

    :param entries: The entries.
    :returns: The resources, the slowest first. The requests that name none have an empty kind.
    """
    rows = latency_by(entries, "resource_locator")
    resources = resolve_resources(str(locator) for (locator,) in rows)
    nothing = ResolvedResource(kind="", resource_id=None, name="")
    retval: list[LatencyResource] = []
    for (locator,), times in rows.items():
        resource = resources.get(str(locator), nothing)
        row = LatencyResource(kind=resource.kind, resource_id=resource.resource_id, name=resource.name, **times)
        retval.append(row)
    retval.sort(key=slowest_first)
    return retval


def command_times(entries: QuerySet[SAMJournal]) -> list[LatencyCommand]:
    """
    Return how long each command of each kind of resource took.

    :param entries: The entries.
    :returns: The commands, the slowest first.
    """
    rows = latency_by(entries, "thing", "command")
    retval: list[LatencyCommand] = []
    for (thing, command), times in rows.items():
        retval.append(LatencyCommand(thing=str(thing), command=str(command), **times))
    retval.sort(key=slowest_first)
    return retval


def model_times(prompts: QuerySet[SAMJournal]) -> list[LatencyModel]:
    """
    Return how long the prompts that each LLM answered took.

    :param prompts: The entries, with their ``model`` and ``provider_locator``.
    :returns: The LLMs, the slowest first.
    """
    rows = latency_by(prompts, "model", "provider_locator")
    providers = resolve_resources(str(locator) for (_, locator) in rows)
    retval: list[LatencyModel] = []
    for (model, locator), times in rows.items():
        provider = providers.get(str(locator))
        provider_name = provider.name if provider is not None else ""
        retval.append(LatencyModel(model=str(model), provider=provider_name, **times))
    retval.sort(key=slowest_first)
    return retval


def slowest_requests(entries: QuerySet[SAMJournal]) -> list[SlowRequest]:
    """
    Return the slowest requests, failed ones included.

    :param entries: The entries.
    :returns: At most :data:`~smarter.apps.core.account.api.web.reports.contract.MAX_SLOWEST_REQUESTS`, the slowest
        first.
    """
    slowest = entries.filter(IS_TIMED).order_by("-duration_ms", "-created_at", "key")[:MAX_SLOWEST_REQUESTS]
    keys = list(slowest.values_list("key", flat=True))
    # the LLM of each is read for these few alone, not for every request that the database sorts.
    found = SAMJournal.objects.filter(key__in=keys).annotate(model=request_charge("model"))
    rows = found.values(
        "key",
        "created_at",
        "duration_ms",
        "status_code",
        "thing",
        "command",
        "resource_locator",
        "user_id",
        "model",
    )
    by_key = {row["key"]: row for row in rows}
    resources = resolve_resources(row["resource_locator"] for row in by_key.values())
    profiles = first_profiles(row["user_id"] for row in by_key.values())
    retval: list[SlowRequest] = []
    for key in keys:
        # an entry that was deleted between the two queries is left out.
        row = by_key.get(key)
        if row is None:
            continue
        resource: Optional[ResolvedResource] = resources.get(row["resource_locator"])
        profile = profiles.get(row["user_id"], {})
        request = SlowRequest(
            key=key,
            created_at=row["created_at"],
            duration_ms=row["duration_ms"],
            status_code=row["status_code"],
            thing=row["thing"],
            command=row["command"],
            resource_kind=resource.kind if resource is not None else "",
            resource_name=resource.name if resource is not None else "",
            model=row["model"],
            username=profile.get("user__username", ""),
        )
        retval.append(request)
    return retval


def build_latency_report(user_profile: UserProfile, query: LatencyQuery) -> LatencyReport:
    """
    Build the latency report: how long the requests of a range of days took.

    :param user_profile: The signed-in user's profile.
    :param query: The report's query.
    :returns: The report, of the requests that the user may see.
    :raises UsageQueryError: if the range can't be reported.
    """
    today = today_utc()
    start, end = journal_range(query.granularity, query.start, query.end, today)
    starts = period_starts(query.granularity, start, end)
    first_time, after_last_time = range_bounds(start, end)
    scope = usage_scope(user_profile)
    in_range = SAMJournal.objects.filter(created_at__gte=first_time, created_at__lt=after_last_time)
    entries = entries_of_kind(visible_entries(in_range, user_profile, scope), query.kind)
    totals = latency_by(entries)[()]
    commands: list[LatencyCommand] = []
    models: list[LatencyModel] = []
    if query.kind == "commands":
        commands = command_times(entries)
    else:
        prompts = entries.annotate(
            model=request_charge("model"), provider_locator=request_charge("resource_locator", only_providers=True)
        )
        models = model_times(prompts)
    report = LatencyReport(
        scope=scope,
        kind=query.kind,
        granularity=query.granularity,
        start=start,
        end=end,
        earliest=earliest_day(today),
        journal_enabled=switch_is_active(SmarterWaffleSwitches.ENABLE_JOURNAL),
        totals=LatencyTimes(**totals),
        periods=period_times(entries, query.granularity, starts),
        resources=resource_times(entries),
        commands=commands,
        models=models,
        slowest=slowest_requests(entries),
    )
    return report


__all__ = [
    "PERCENTILES",
    "build_latency_report",
    "entries_of_kind",
    "latency_by",
    "nearest_rank",
]
