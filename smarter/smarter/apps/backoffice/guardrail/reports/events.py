"""
Builds the Guardrail reports from the rows of :class:`~smarter.apps.backoffice.guardrail.models.GuardrailEvent`.

- :func:`build_summary`: every guardrail that the user may read, and its events over a range of days;
- :func:`build_detail`: one guardrail's events by day or week, and by outcome, stage, severity and source;
- :func:`build_events_page`: a page of events, newest first;
- :func:`build_review`: mark events as reviewed.

Nothing is recorded for the reports alone. They count events, so findings and errors, not prompts: a guardrail that
finds two things in one prompt records two, and one that finds nothing records none.

Every report counts only the user's :func:`~smarter.apps.backoffice.guardrail.services.visibility.visible_events`, those
of the LLMClients and Proxies that they manage, even for a guardrail of their own.

:func:`~smarter.apps.backoffice.guardrail.tasks.purge_guardrail_events` deletes events after
:data:`~smarter.apps.backoffice.guardrail.tasks.EVENT_RETENTION_DAYS` days, except those that await review, so a range
starts no earlier than :func:`earliest_day`: an older day would count only the events that were left. The number of
events that await review counts every day's.
"""

from datetime import date, datetime, timedelta
from typing import Optional

from django.db.models import Count, Max, Q, QuerySet

from smarter.apps.backoffice.guardrail.api.web.reports.contract import (
    GuardrailDetailPeriod,
    GuardrailDetailQuery,
    GuardrailDetailReport,
    GuardrailEventCounts,
    GuardrailEventsPage,
    GuardrailEventsQuery,
    GuardrailOutcomeRow,
    GuardrailReportEvent,
    GuardrailReviewRequest,
    GuardrailReviewResult,
    GuardrailSeverityRow,
    GuardrailSourceKind,
    GuardrailSourceRow,
    GuardrailStageRow,
    GuardrailSummaryQuery,
    GuardrailSummaryReport,
    GuardrailSummaryRow,
)
from smarter.apps.backoffice.guardrail.models import (
    AWAITING_REVIEW,
    Guardrail,
    GuardrailDisposition,
    GuardrailEvent,
    awaiting_review,
)
from smarter.apps.backoffice.guardrail.services.events import review_events
from smarter.apps.backoffice.guardrail.services.visibility import (
    reviewable_events,
    visible_events,
)
from smarter.apps.backoffice.guardrail.tasks import EVENT_RETENTION_DAYS
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.lib.reports.periods import (
    TRUNCATE,
    UsageQueryError,
    as_date,
    period_starts,
    range_bounds,
    report_range,
    today_utc,
)
from smarter.lib.reports.remainder import UNATTRIBUTED
from smarter.lib.typing import SmarterDictType

FAILED = Q(error__gt="")
"""The condition of the events of a guardrail that failed to run, which say why in ``error``."""


###############################################################################
# What every report shares
###############################################################################
def event_counts() -> SmarterDictType:
    """
    Return the aggregates of a set of events: the database's part of :class:`GuardrailEventCounts`.

    :returns: The aggregates by name, for ``aggregate()`` or ``annotate()``: ``events``, ``errors``, ``blocked``,
        ``redacted`` and ``monitored``.
    """
    retval: SmarterDictType = {
        "events": Count("id"),
        "errors": Count("id", filter=FAILED),
        "blocked": Count("id", filter=Q(disposition=GuardrailDisposition.BLOCKED)),
        "redacted": Count("id", filter=Q(disposition=GuardrailDisposition.REDACTED)),
        "monitored": Count("id", filter=Q(disposition=GuardrailDisposition.MONITORED)),
    }
    return retval


def counts_of(row: SmarterDictType) -> SmarterDictType:
    """
    Return the fields of :class:`GuardrailEventCounts`, from a row of :func:`event_counts`.

    :param row: The row, which may have other columns too.
    :returns: The fields, with the ``findings``: the events that aren't errors.
    """
    retval = {name: row[name] for name in event_counts()}
    retval["findings"] = row["events"] - row["errors"]
    return retval


def grouped(events: QuerySet[GuardrailEvent], *columns: str) -> list[SmarterDictType]:
    """
    Return the counts of each value of some columns.

    :param events: The events.
    :param columns: The columns.
    :returns: A row per value, with its columns and its :func:`event_counts`, by value.
    """
    retval: list[SmarterDictType] = list(events.values(*columns).annotate(**event_counts()).order_by(*columns))
    return retval


def totals_of(events: QuerySet[GuardrailEvent]) -> GuardrailEventCounts:
    """
    Return the counts of a set of events.

    :param events: The events.
    :returns: Their counts.
    """
    row = events.aggregate(**event_counts())
    return GuardrailEventCounts(**counts_of(row))


def earliest_day(today: date) -> date:
    """
    Return the first day whose events are all kept.

    :param today: Today, in UTC.
    :returns: The first of the last :data:`~smarter.apps.backoffice.guardrail.tasks.EVENT_RETENTION_DAYS` days, today
        included.
    """
    retval = today - timedelta(days=EVENT_RETENTION_DAYS - 1)
    return retval


def event_range(query: GuardrailSummaryQuery, granularity: str, today: date) -> tuple[date, date]:
    """
    Return the range of days that a report covers, no earlier than :func:`earliest_day`.

    :param query: The report's query.
    :param granularity: The length of its periods, which decides the default range.
    :param today: Today, in UTC.
    :returns: The first and last days. A range that starts too early is cut, and the report says where it starts.
    :raises UsageQueryError: if the range ends before it starts, or before :func:`earliest_day`.
    """
    start, end = report_range(granularity, query.start, query.end, today)  # type: ignore[arg-type]
    earliest = earliest_day(today)
    if end < earliest:
        raise UsageQueryError("The range ends before the earliest day whose events are kept.")
    return max(start, earliest), end


def in_range(events: QuerySet[GuardrailEvent], start: date, end: date) -> QuerySet[GuardrailEvent]:
    """
    Only the events of a range of days.

    :param events: The events.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The events.
    """
    first_time, after_last_time = range_bounds(start, end)
    retval = events.filter(created_at__gte=first_time, created_at__lt=after_last_time)
    return retval


def reportable_guardrails(user: User, events: QuerySet[GuardrailEvent]) -> QuerySet[Guardrail]:
    """
    Return the guardrails that a user may report on.

    :param user: The user.
    :param events: The events that the user may see.
    :returns: The guardrails that they may read, and any other that screened their prompts, e.g. one that is no longer
        shared with them.
    """
    readable = Guardrail.objects.with_read_permission_for(user=user).values("id")  # type: ignore[attr-defined]
    triggered = events.filter(guardrail__isnull=False).order_by().values("guardrail_id")
    retval = Guardrail.objects.filter(Q(id__in=readable) | Q(id__in=triggered))
    return retval


###############################################################################
# The summary
###############################################################################
SummaryKey = tuple[Optional[int], str]
"""A row of the summary: a guardrail's id, or, for the deleted guardrails of one name, None and the name."""


def summary_key(row: SmarterDictType) -> SummaryKey:
    """
    Return the summary's row of some events.

    :param row: A row of the events, with their ``guardrail_id`` and ``guardrail_name``.
    :returns: The row's key. A guardrail that was renamed has one row, whatever name its events have.
    """
    guardrail_id = row["guardrail_id"]
    if guardrail_id is None:
        return None, row["guardrail_name"]
    return guardrail_id, ""


def summary_rows(user: User, events: QuerySet[GuardrailEvent]) -> dict[SummaryKey, GuardrailSummaryRow]:
    """
    Return the summary's rows, without their counts: each guardrail, by name, then each name of deleted ones.

    :param user: The user.
    :param events: The events that the user may see.
    :returns: The rows, by :func:`summary_key`.
    """
    retval: dict[SummaryKey, GuardrailSummaryRow] = {}
    for guardrail in reportable_guardrails(user, events).order_by("name", "id"):
        retval[(guardrail.pk, "")] = GuardrailSummaryRow(
            guardrail_id=guardrail.pk,
            name=guardrail.name,
            category=guardrail.category,  # type: ignore[arg-type]
            mode=guardrail.mode,  # type: ignore[arg-type]
            is_active=guardrail.is_active,
        )
    of_deleted = events.filter(guardrail__isnull=True)
    names = of_deleted.order_by("guardrail_name").values_list("guardrail_name", flat=True).distinct()
    for name in names:
        retval[(None, name)] = GuardrailSummaryRow(
            guardrail_id=None, name=name, category=None, mode=None, is_active=None
        )
    return retval


def build_summary(user_profile: UserProfile, query: GuardrailSummaryQuery) -> GuardrailSummaryReport:
    """
    Return every guardrail that a user may report on, and its events over a range of days.

    :param user_profile: The user's profile.
    :param query: The range.
    :returns: The report. The deleted guardrails of one name share a row.
    :raises UsageQueryError: if the range can't be reported.
    """
    user = user_profile.user
    today = today_utc()
    start, end = event_range(query, "day", today)
    events = visible_events(user)
    ranged = in_range(events, start, end)
    rows = summary_rows(user, events)

    for counted in grouped(ranged, "guardrail_id", "guardrail_name"):
        row = rows.get(summary_key(counted))
        # an event recorded since the rows were read has none.
        if row is None:
            continue
        for name, count in counts_of(counted).items():
            setattr(row, name, getattr(row, name) + count)

    any_day = events.values("guardrail_id", "guardrail_name").annotate(
        waiting=Count("id", filter=awaiting_review()), latest=Max("created_at")
    )
    for of_any_day in any_day.order_by():
        row = rows.get(summary_key(dict(of_any_day)))
        if row is None:
            continue
        row.awaiting_review += of_any_day["waiting"]
        latest = of_any_day["latest"]
        if row.last_event_at is None or latest > row.last_event_at:
            row.last_event_at = latest

    guardrails = list(rows.values())
    retval = GuardrailSummaryReport(
        scope=usage_scope(user_profile),
        start=start,
        end=end,
        earliest=earliest_day(today),
        awaiting_review=sum(row.awaiting_review for row in guardrails),
        totals=totals_of(ranged),
        guardrails=guardrails,
    )
    return retval


###############################################################################
# A guardrail's detail
###############################################################################
def detail_guardrail(user_profile: UserProfile, guardrail_id: int) -> Optional[Guardrail]:
    """
    Return a guardrail that a user may report on.

    :param user_profile: The user's profile.
    :param guardrail_id: The guardrail's id.
    :returns: The guardrail, or None if there is none that they may report on.
    """
    user = user_profile.user
    guardrails = reportable_guardrails(user, visible_events(user))
    retval = guardrails.filter(pk=guardrail_id).first()
    return retval


def detail_periods(
    events: QuerySet[GuardrailEvent], granularity: str, start: date, end: date
) -> list[GuardrailDetailPeriod]:
    """
    Return the events of each period of a range.

    :param events: The range's events.
    :param granularity: The length of the periods: ``day`` or ``week``.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: Every period, oldest first, those without events too.
    """
    by_start: dict[date, GuardrailDetailPeriod] = {}
    for first_day in period_starts(granularity, start, end):  # type: ignore[arg-type]
        by_start[first_day] = GuardrailDetailPeriod(start=first_day)
    truncate = TRUNCATE[granularity]
    for row in grouped(events.annotate(period=truncate("created_at")), "period"):
        first_day = as_date(row["period"])
        by_start[first_day] = GuardrailDetailPeriod(start=first_day, **counts_of(row))
    return list(by_start.values())


def source_rows(events: QuerySet[GuardrailEvent]) -> list[GuardrailSourceRow]:
    """
    Return the events of each LLMClient and Proxy, the most events first.

    :param events: The events.
    :returns: The rows. The events whose LLMClient or Proxy was deleted share one, which is named
        :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.
    """
    retval: list[GuardrailSourceRow] = []
    for row in grouped(events, "llmclient_id", "llmclient__name", "proxy_id", "proxy__name"):
        kind: Optional[GuardrailSourceKind] = None
        source_id: Optional[int] = None
        name = UNATTRIBUTED
        if row["llmclient_id"] is not None:
            kind, source_id, name = "llmclient", row["llmclient_id"], row["llmclient__name"]
        elif row["proxy_id"] is not None:
            kind, source_id, name = "proxy", row["proxy_id"], row["proxy__name"]
        retval.append(GuardrailSourceRow(kind=kind, source_id=source_id, name=name, **counts_of(row)))
    retval.sort(key=lambda source: (-source.events, source.name))
    return retval


def build_detail(user_profile: UserProfile, guardrail: Guardrail, query: GuardrailDetailQuery) -> GuardrailDetailReport:
    """
    One guardrail, and its events over a range of days.

    :param user_profile: The user's profile.
    :param guardrail: The guardrail, one of :func:`detail_guardrail`.
    :param query: The range and the length of its periods.
    :returns: The report.
    :raises UsageQueryError: if the range can't be reported.
    """
    today = today_utc()
    start, end = event_range(query, query.granularity, today)
    events = visible_events(user_profile.user).filter(guardrail=guardrail)
    ranged = in_range(events, start, end)
    any_day = events.aggregate(waiting=Count("id", filter=awaiting_review()), latest=Max("created_at"))

    outcomes = [
        GuardrailOutcomeRow(disposition=row["disposition"], **counts_of(row)) for row in grouped(ranged, "disposition")
    ]
    stages = [GuardrailStageRow(stage=row["stage"], **counts_of(row)) for row in grouped(ranged, "stage")]
    severities = [
        GuardrailSeverityRow(severity=row["severity"], **counts_of(row)) for row in grouped(ranged, "severity")
    ]
    retval = GuardrailDetailReport(
        scope=usage_scope(user_profile),
        guardrail_id=guardrail.pk,
        name=guardrail.name,
        description=guardrail.description or "",
        category=guardrail.category,  # type: ignore[arg-type]
        strategy=guardrail.strategy,  # type: ignore[arg-type]
        stage=guardrail.stage,  # type: ignore[arg-type]
        action=guardrail.action,  # type: ignore[arg-type]
        mode=guardrail.mode,  # type: ignore[arg-type]
        severity=guardrail.severity,
        is_active=guardrail.is_active,
        granularity=query.granularity,
        start=start,
        end=end,
        earliest=earliest_day(today),
        awaiting_review=any_day["waiting"],
        last_event_at=any_day["latest"],
        totals=totals_of(ranged),
        periods=detail_periods(ranged, query.granularity, start, end),
        outcomes=outcomes,
        stages=stages,
        severities=severities,
        sources=source_rows(ranged),
    )
    return retval


###############################################################################
# Events, and their review
###############################################################################
def filtered(events: QuerySet[GuardrailEvent], query: GuardrailEventsQuery) -> QuerySet[GuardrailEvent]:
    """
    Return only the events that a query asks for.

    :param events: The events.
    :param query: The query, each of whose fields narrows them.
    :returns: The events.
    """
    conditions: SmarterDictType = {}
    if query.guardrail is not None:
        conditions["guardrail_id"] = query.guardrail
    if query.llmclient is not None:
        conditions["llmclient_id"] = query.llmclient
    if query.proxy is not None:
        conditions["proxy_id"] = query.proxy
    if query.category is not None:
        conditions["category"] = query.category
    if query.disposition is not None:
        conditions["disposition"] = query.disposition
    if query.deleted_guardrail is not None:
        conditions["guardrail__isnull"] = True
        conditions["guardrail_name"] = query.deleted_guardrail
    retval = events.filter(**conditions)
    if query.review == "awaiting":
        retval = retval.filter(awaiting_review())
    if query.review == "reviewed":
        retval = retval.filter(reviewed=True)
    return retval


def report_event(event: GuardrailEvent, can_review: bool) -> GuardrailReportEvent:
    """
    Return an event, as the reports list it.

    :param event: The row, whose ``llmclient``, ``proxy`` and ``reviewed_by`` should be fetched with it.
    :param can_review: Whether the user may mark it as reviewed.
    :returns: The event.
    """
    source_kind: Optional[GuardrailSourceKind] = None
    source_id: Optional[int] = None
    source_name = ""
    if event.llmclient is not None:
        source_kind, source_id, source_name = "llmclient", event.llmclient.pk, event.llmclient.name
    elif event.proxy is not None:
        source_kind, source_id, source_name = "proxy", event.proxy.pk, event.proxy.name
    is_awaiting = event.disposition in AWAITING_REVIEW and not event.reviewed
    created_at: datetime = event.created_at  # type: ignore[assignment]
    retval = GuardrailReportEvent(
        id=event.pk,
        created_at=created_at,
        guardrail_id=event.guardrail_id,  # type: ignore[attr-defined]
        guardrail_name=event.guardrail_name,
        source_kind=source_kind,
        source_id=source_id,
        source_name=source_name,
        session_key=event.session_key,
        stage=event.stage,  # type: ignore[arg-type]
        category=event.category,  # type: ignore[arg-type]
        strategy=event.strategy,  # type: ignore[arg-type]
        action=event.action,  # type: ignore[arg-type]
        mode=event.mode,  # type: ignore[arg-type]
        disposition=event.disposition,  # type: ignore[arg-type]
        severity=event.severity,
        confidence=event.confidence,
        excerpt=event.excerpt,
        rationale=event.rationale,
        error=event.error,
        awaiting_review=is_awaiting,
        can_review=can_review,
        reviewed=event.reviewed,
        reviewed_by=event.reviewed_by.username if event.reviewed_by else None,
        reviewed_at=event.reviewed_at,
    )
    return retval


def build_events_page(user_profile: UserProfile, query: GuardrailEventsQuery) -> GuardrailEventsPage:
    """
    Return a page of the events that a user may see, newest first.

    :param user_profile: The user's profile.
    :param query: The filters, and which page. A page's cursor is the id of its last event, so that every page costs the
        same, however deep.
    :returns: The page.
    """
    visible = visible_events(user_profile.user)
    events = filtered(visible, query)
    if query.before is not None:
        events = events.filter(pk__lt=query.before)
    newest_first = events.select_related("llmclient", "proxy", "reviewed_by").order_by("-pk")
    # one more than the page, to know whether there is a next page.
    rows = list(newest_first[: query.limit + 1])
    page_rows = rows[: query.limit]
    next_cursor: Optional[int] = None
    if len(rows) > query.limit:
        next_cursor = page_rows[-1].pk
    page_ids = [row.pk for row in page_rows]
    on_the_page = GuardrailEvent.objects.filter(pk__in=page_ids)
    reviewable_ids = set(reviewable_events(user_profile.user, on_the_page).values_list("pk", flat=True))
    retval = GuardrailEventsPage(
        scope=usage_scope(user_profile),
        awaiting_review=visible.filter(awaiting_review()).count(),
        events=[report_event(row, row.pk in reviewable_ids) for row in page_rows],
        next_cursor=next_cursor,
    )
    return retval


def build_review(user_profile: UserProfile, request: GuardrailReviewRequest) -> GuardrailReviewResult:
    """
    Mark events as reviewed, by a user.

    :param user_profile: The user's profile.
    :param request: The events' ids. One that the user may not see, or may not review, or that was already
        reviewed, is left as it is.
    :returns: How many were marked, and how many still await review.
    """
    user = user_profile.user
    events = visible_events(user)
    reviewed = review_events(events.filter(pk__in=request.event_ids), user)
    retval = GuardrailReviewResult(reviewed=reviewed, awaiting_review=events.filter(awaiting_review()).count())
    return retval


__all__ = [
    "build_detail",
    "build_events_page",
    "build_review",
    "build_summary",
    "detail_guardrail",
    "earliest_day",
]
