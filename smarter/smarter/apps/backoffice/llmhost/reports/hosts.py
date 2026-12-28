"""
The LLMHosts report: what is running, what it did over a range of days, and what its nodes cost.

:func:`build_llmhosts_report` is made of what Smarter records anyway. An LLMHost's
:class:`~smarter.apps.backoffice.llmhost.models.LLMHostEvent` rows have its launches, its errors, and each change of its
status, from which :func:`status_hours` adds up how long it was deployed, and serving. The charges of each
LLMHostCompute (:func:`~smarter.apps.backoffice.llmhost.tasks.compute.charge_llmhost_computes`), an hour of its ready
nodes at a time, are what the nodes cost. A charge names the compute, not the LLMHosts that ran on it, so an LLMHost has
only an estimate.

Who sees whose LLMHosts is :func:`~smarter.apps.core.account.reports.scope.usage_scope`'s decision: everyone's for a
superuser, their account's for its administrator, else only their own. A deleted LLMHost's events name no owner, so only
a superuser sees them.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from django.db.models import Count, Q, QuerySet
from django.utils import timezone

from smarter.apps.backoffice.llmhost.api.web.reports.contract import (
    MAX_EVENTS,
    LLMHostComputeRow,
    LLMHostCostPeriod,
    LLMHostReportEvent,
    LLMHostReportRow,
    LLMHostReportTotals,
    LLMHostsQuery,
    LLMHostsReport,
)
from smarter.apps.backoffice.llmhost.manifest.enum import (
    SAMLLMHostEventType,
    SAMLLMHostStatusEnum,
)
from smarter.apps.backoffice.llmhost.models import LLMHost, LLMHostCompute, LLMHostEvent
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.models.charge import get_daily_actuals
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.account.reports.users import visible_profiles
from smarter.lib.reports.contract import Granularity, UsageScope
from smarter.lib.reports.periods import (
    next_period_start,
    period_start,
    period_starts,
    range_bounds,
    report_range,
    today_utc,
)

SERVING = (SAMLLMHostStatusEnum.ACTIVE.value, SAMLLMHostStatusEnum.DEGRADED.value)
"""The statuses in which an LLMHost has a replica that answers."""


def number(value: Optional[Decimal]) -> Optional[float]:
    """
    Return an amount as a number, or None if there is none.

    :param value: The amount, or None.
    :returns: The number.
    """
    if value is None:
        return None
    return float(value)


###############################################################################
# LLMHosts
###############################################################################
@dataclass
class StatusHours:
    """
    How long an LLMHost was deployed, and serving, in a range of time.

    It adds up the periods between the LLMHost's events. The hours in which it served are deployed hours too.
    """

    deployed: float = 0.0
    serving: float = 0.0

    def add(self, status: str, start: datetime, end: datetime) -> None:
        """
        Add the time that the LLMHost had a status.

        :param status: The status.
        :param start: Since when.
        :param end: Until when.
        """
        if end <= start:
            return
        hours = (end - start).total_seconds() / 3600
        if status in SAMLLMHostStatusEnum.deployed():
            self.deployed += hours
        if status in SERVING:
            self.serving += hours


def status_hours(
    llmhosts: Iterable[LLMHost], first_time: datetime, after_last_time: datetime
) -> dict[int, StatusHours]:
    """
    Return how long each LLMHost was deployed, and serving, in a range of time, by its events.

    Each event has the status that the LLMHost had after it, which lasts until its next event.

    :param llmhosts: The LLMHosts.
    :param first_time: The range's first moment.
    :param after_last_time: The moment after the range, or now if that is earlier.
    :returns: Each LLMHost's hours, by its id. One without events has none.
    """
    ids = [llmhost.pk for llmhost in llmhosts]
    retval = {llmhost_id: StatusHours() for llmhost_id in ids}
    events = LLMHostEvent.objects.filter(llmhost_id__in=ids, created_at__lt=after_last_time)
    events = events.order_by("llmhost_id", "created_at", "id")
    previous: Optional[tuple[int, str, datetime]] = None
    for event in events.only("llmhost_id", "status", "created_at"):
        llmhost_id = event.llmhost_id  # type: ignore[attr-defined]
        created_at = event.created_at
        if llmhost_id is None or created_at is None:
            continue
        if previous is not None:
            previous_id, previous_status, since = previous
            until = created_at if previous_id == llmhost_id else after_last_time
            retval[previous_id].add(previous_status, max(since, first_time), until)
        previous = (llmhost_id, event.status, created_at)
    if previous is not None:
        previous_id, previous_status, since = previous
        retval[previous_id].add(previous_status, max(since, first_time), after_last_time)
    return retval


def event_counts(events: QuerySet[LLMHostEvent]) -> dict[int, tuple[int, int]]:
    """
    Return how often each LLMHost was launched, and had an error.

    :param events: The range's events.
    :returns: Each LLMHost's launches and errors, by its id.
    """
    launched = Count("id", filter=Q(event_type=SAMLLMHostEventType.LAUNCHED.value))
    errors = Count("id", filter=Q(event_type=SAMLLMHostEventType.ERROR.value))
    rows = events.order_by().values("llmhost_id").annotate(launches=launched, errors=errors)
    retval: dict[int, tuple[int, int]] = {}
    for row in rows:
        retval[row["llmhost_id"]] = (row["launches"], row["errors"])
    return retval


def llmhost_row(llmhost: LLMHost, counts: tuple[int, int], hours: StatusHours) -> LLMHostReportRow:
    """
    Return the report's row of one LLMHost.

    :param llmhost: The LLMHost, with its owner and compute.
    :param counts: Its launches and errors in the range.
    :param hours: How long it was deployed, and serving, in the range.
    :returns: The row.
    """
    gpus = 0
    if llmhost.is_deployed:
        gpus = llmhost.gpu_count * llmhost.replicas
    cost_per_hour: Optional[Decimal] = None
    if llmhost.cost_per_hour is not None:
        # an LLMHost's cost_per_hour is one replica's.
        cost_per_hour = llmhost.cost_per_hour * llmhost.replicas
    compute_name: Optional[str] = None
    if llmhost.compute is not None:
        compute_name = llmhost.compute.name
    launches, errors = counts
    retval = LLMHostReportRow(
        llmhost_id=llmhost.pk,
        name=llmhost.name,
        username=llmhost.user_profile.user.username,
        company_name=llmhost.user_profile.account.company_name or "",
        status=llmhost.status,  # type: ignore[arg-type]
        engine=llmhost.inference_engine,
        model=llmhost.model_repository,
        compute=compute_name,
        replicas=llmhost.replicas,
        ready_replicas=llmhost.ready_replicas,
        gpus=gpus,
        gpu_type=llmhost.gpu_type or "",
        deployed_at=llmhost.deployed_at,
        uptime_hours=llmhost.uptime_hours,
        cost_per_hour=number(cost_per_hour),
        estimated_cost=number(llmhost.estimated_cost),
        launches=launches,
        errors=errors,
        hours_deployed=round(hours.deployed, 2),
        hours_serving=round(hours.serving, 2),
    )
    return retval


def row_order(row: LLMHostReportRow) -> tuple[int, str, int]:
    """
    Return the key that sorts a row: those in error first, then the others that are deployed, then the rest, by name.

    :param row: The row.
    :returns: Its sort key.
    """
    position = 2
    if row.status == SAMLLMHostStatusEnum.ERROR.value:
        position = 0
    elif row.status in SAMLLMHostStatusEnum.deployed():
        position = 1
    return (position, row.name, row.llmhost_id)


###############################################################################
# Computes
###############################################################################
def compute_rows(
    profiles: QuerySet[UserProfile], granularity: Granularity, start: date, end: date
) -> tuple[list[LLMHostComputeRow], list[LLMHostCostPeriod]]:
    """
    Return what the nodes of some users' LLMHostComputes cost over a range.

    :param profiles: The users' profiles.
    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: A row per compute, the costliest first, and the cost of every period of the range, oldest first.
    :raises UsageQueryError: if the range has too many periods.
    """
    by_start: dict[date, LLMHostCostPeriod] = {}
    for first_day in period_starts(granularity, start, end):
        last_day = next_period_start(granularity, first_day) - timedelta(days=1)
        by_start[first_day] = LLMHostCostPeriod(start=first_day, end=last_day)
    computes = LLMHostCompute.objects.filter(user_profile__in=profiles).order_by("name", "pk")
    compute_list = list(computes.select_related("user_profile__user", "user_profile__account"))
    host_rows = LLMHost.objects.filter(compute__in=compute_list).order_by().values("compute_id")
    host_counts = {row["compute_id"]: row["count"] for row in host_rows.annotate(count=Count("id"))}
    first_time, _ = range_bounds(start, end)
    daily = get_daily_actuals([compute.record_locator for compute in compute_list], first_time)
    rows: list[LLMHostComputeRow] = []
    for compute in compute_list:
        hours_charged = 0
        cost = 0.0
        for day, actuals in daily[compute.record_locator].items():
            if day > end:
                continue
            hours_charged += actuals.records
            cost += float(actuals.total_cost)
            by_start[period_start(granularity, day)].cost += float(actuals.total_cost)
        row = LLMHostComputeRow(
            compute_id=compute.pk,
            name=compute.name,
            username=compute.user_profile.user.username,
            company_name=compute.user_profile.account.company_name or "",
            instance_type=compute.instance_type,
            ready_nodes=compute.ready_nodes,
            max_nodes=compute.max_nodes,
            price_per_hour=number(compute.price_per_hour),
            llmhosts=host_counts.get(compute.pk, 0),
            hours_charged=hours_charged,
            cost=cost,
        )
        rows.append(row)
    rows.sort(key=lambda row: (-row.cost, row.name))
    return rows, list(by_start.values())


###############################################################################
# Events
###############################################################################
def visible_events(profiles: QuerySet[UserProfile], scope: UsageScope) -> QuerySet[LLMHostEvent]:
    """
    Return the events that a user may see: those of the LLMHosts that they may, and for a superuser, of deleted ones.

    :param profiles: The profiles that the user may see.
    :param scope: Their :func:`~smarter.apps.core.account.reports.scope.usage_scope`.
    :returns: The events.
    """
    condition = Q(llmhost__user_profile__in=profiles)
    if scope == "all":
        condition |= Q(llmhost__isnull=True)
    retval = LLMHostEvent.objects.filter(condition)
    return retval


def report_event(event: LLMHostEvent) -> LLMHostReportEvent:
    """
    Return an event as the report lists it.

    :param event: The event.
    :returns: It, without its ``details``.
    """
    retval = LLMHostReportEvent(
        event_id=event.pk,
        created_at=event.created_at,
        llmhost_id=event.llmhost_id,  # type: ignore[attr-defined]
        name=event.llmhost_name,
        event_type=event.event_type,  # type: ignore[arg-type]
        status=event.status,  # type: ignore[arg-type]
        message=event.message,
    )
    return retval


###############################################################################
# The report
###############################################################################
def report_totals(rows: list[LLMHostReportRow], computes: list[LLMHostComputeRow]) -> LLMHostReportTotals:
    """
    Return the report's rows, added up.

    :param rows: The LLMHosts.
    :param computes: The computes.
    :returns: The totals.
    """
    retval = LLMHostReportTotals(llmhosts=len(rows))
    for row in rows:
        retval.launches += row.launches
        retval.errors += row.errors
        retval.gpus += row.gpus
        if row.status == SAMLLMHostStatusEnum.ACTIVE.value:
            retval.active += 1
        if row.status == SAMLLMHostStatusEnum.ERROR.value:
            retval.in_error += 1
        if row.status in SAMLLMHostStatusEnum.deployed():
            retval.deployed += 1
            retval.cost_per_hour += row.cost_per_hour or 0.0
    for compute in computes:
        retval.compute_cost += compute.cost
    return retval


def build_llmhosts_report(user_profile: UserProfile, query: LLMHostsQuery) -> LLMHostsReport:
    """
    Return the LLMHosts of the users whom a user may see, over a range of days.

    :param user_profile: The signed-in user's profile.
    :param query: The report's granularity and range.
    :returns: The report.
    :raises UsageQueryError: if the range can't be reported.
    """
    start, end = report_range(query.granularity, query.start, query.end, today_utc())
    scope = usage_scope(user_profile)
    profiles = visible_profiles(user_profile, scope)
    computes, periods = compute_rows(profiles, query.granularity, start, end)
    first_time, after_last_time = range_bounds(start, end)
    events = visible_events(profiles, scope).filter(created_at__gte=first_time, created_at__lt=after_last_time)
    counts = event_counts(events)
    llmhosts = LLMHost.objects.filter(user_profile__in=profiles)
    llmhost_list = list(llmhosts.select_related("user_profile__user", "user_profile__account", "compute"))
    hours = status_hours(llmhost_list, first_time, min(after_last_time, timezone.now()))
    rows = [llmhost_row(llmhost, counts.get(llmhost.pk, (0, 0)), hours[llmhost.pk]) for llmhost in llmhost_list]
    rows.sort(key=row_order)
    latest = events.order_by("-created_at", "-id")[:MAX_EVENTS]
    retval = LLMHostsReport(
        scope=scope,
        granularity=query.granularity,
        start=start,
        end=end,
        totals=report_totals(rows, computes),
        periods=periods,
        llmhosts=rows,
        computes=computes,
        events=[report_event(event) for event in latest],
        event_count=events.count(),
    )
    return retval


__all__ = [
    "SERVING",
    "StatusHours",
    "build_llmhosts_report",
    "compute_rows",
    "event_counts",
    "llmhost_row",
    "report_event",
    "report_totals",
    "row_order",
    "status_hours",
    "visible_events",
]
