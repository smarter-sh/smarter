"""
The Interview reports: what an Interview's runs add up to, a page of its runs, and their CSV.

The web console's Interview reports api, :mod:`smarter.apps.interview.api.web.reports.views`, answers from these
functions. Each run's answers are in its record, :attr:`~smarter.apps.interview.models.InterviewSession.result`, which
Smarter saves when the run ends, so the steps' tallies count the runs that ended. A run in progress counts only in
``runs``.

**Who sees which runs.** A run belongs to the chat session of an LLMClient, and its answers belong to the person who
gave them. So a user sees the runs of an Interview as follows:

- a superuser sees every run;
- the Interview's owner sees the runs of every LLMClient that uses it;
- anyone else who may read the Interview sees the runs of the LLMClients that they own;
- anyone who may not read the Interview sees nothing: the api answers 404.

Answers can hold personal data, e.g. an email address that a field asked for. Nothing of a run is ever logged.
"""

import csv
import io
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Optional

from django.db.models import QuerySet
from django.utils import timezone

from smarter.apps.account.models import UserProfile
from smarter.apps.interview.api.web.reports.contract import (
    InterviewFailureRow,
    InterviewLLMClientRow,
    InterviewOptionCount,
    InterviewOrderItem,
    InterviewOrderSummary,
    InterviewQuizSummary,
    InterviewReport,
    InterviewReportQuery,
    InterviewReportScope,
    InterviewRouteRow,
    InterviewRun,
    InterviewRunAnswer,
    InterviewRunCounts,
    InterviewRunsPage,
    InterviewRunsQuery,
    InterviewStepRow,
)
from smarter.apps.interview.models import Interview, InterviewMode, InterviewSession
from smarter.apps.interview.modes import InterviewRecord
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
"""The first characters with which a spreadsheet reads a cell as a formula.

A person's answer is untrusted text, and a spreadsheet that opens the CSV would run an answer such as
``=HYPERLINK(...)``. :func:`csv_cell` puts an apostrophe before such a cell, which spreadsheets show as text.
"""

CSV_PICK_SEPARATOR = "; "
"""What separates the options that a person picked, in one cell of the CSV."""


###############################################################################
# Who sees which runs
###############################################################################
def report_interview(user_profile: UserProfile, interview_id: int) -> Optional[Interview]:
    """
    Return an Interview that a user may report on.

    :param user_profile: The user's profile.
    :param interview_id: The Interview's id.
    :returns: The Interview, or None if there is none, or the user may not read it.
    """
    user = user_profile.user
    readable = Interview.objects.with_read_permission_for(user)  # type: ignore[attr-defined]
    interview = readable.filter(pk=interview_id).first()
    return interview


def report_scope(user_profile: UserProfile, interview: Interview) -> InterviewReportScope:
    """
    Return whose runs of an Interview a user sees.

    See the module's docstring.

    :param user_profile: The user's profile. They may read the Interview.
    :param interview: The Interview.
    :returns: ``all`` for a superuser, ``interview`` for its owner, ``llmclients`` for anyone else.
    """
    if user_profile.user.is_superuser:
        return "all"
    if interview.user_profile_id == user_profile.pk:  # type: ignore[attr-defined]
        return "interview"
    return "llmclients"


def visible_runs(user_profile: UserProfile, interview: Interview, scope: InterviewReportScope) -> QuerySet:
    """
    Return the runs of an Interview that a user sees.

    :param user_profile: The user's profile.
    :param interview: The Interview.
    :param scope: Whose runs they see, from :func:`report_scope`.
    :returns: The runs, with their LLMClients.
    """
    runs = InterviewSession.objects.filter(interview=interview).select_related("prompt__llmclient")
    if scope == "llmclients":
        runs = runs.filter(prompt__llmclient__user_profile=user_profile)
    return runs


def in_range(runs: QuerySet, query: InterviewReportQuery) -> QuerySet:
    """
    Return the runs that started in a query's range of days.

    :param runs: The runs.
    :param query: The query, whose ``start`` and ``end`` are each optional.
    :returns: The runs that started on or after the first day, and before the end of the last.
    """
    current_timezone = timezone.get_current_timezone()
    if query.start is not None:
        first_moment = datetime.combine(query.start, time.min, tzinfo=current_timezone)
        runs = runs.filter(created_at__gte=first_moment)
    if query.end is not None:
        next_day = query.end + timedelta(days=1)
        end_moment = datetime.combine(next_day, time.min, tzinfo=current_timezone)
        runs = runs.filter(created_at__lt=end_moment)
    return runs


def record_of(run: InterviewSession) -> Optional[InterviewRecord]:
    """
    Return a run's record.

    :param run: The run.
    :returns: Its record, or None if it hasn't ended, or its record can't be read.
    """
    if not run.result:
        return None
    try:
        record = InterviewRecord.model_validate(run.result)
    except ValueError:
        logger.warning("run %s has a record that can't be read.", run.pk)
        return None
    return record


###############################################################################
# The report
###############################################################################
def run_counts(runs: list[InterviewSession], records: list[InterviewRecord]) -> InterviewRunCounts:
    """
    Return how many runs there were, by status, and what their submit tool said.

    :param runs: The runs.
    :param records: The records of those that ended.
    :returns: The counts.
    """
    statuses = Counter(run.status for run in runs)
    counts = InterviewRunCounts(
        started=len(runs),
        in_progress=statuses[InterviewSession.Statuses.IN_PROGRESS],
        finished=statuses[InterviewSession.Statuses.FINISHED],
        timed_out=statuses[InterviewSession.Statuses.TIMED_OUT],
    )
    for record in records:
        if record.submission is None:
            continue
        if record.submission.status == "rejected":
            counts.rejected += 1
        else:
            counts.submitted += 1
    return counts


def step_rows(interview: Interview, records: list[InterviewRecord]) -> list[InterviewStepRow]:
    """
    Return what the records say about each of the Interview's steps.

    :param interview: The Interview.
    :param records: The records of its runs that ended.
    :returns: One row per step, in the manifest's order.
    """
    rows: dict[str, InterviewStepRow] = {}
    picks: dict[str, Counter] = {}
    for step in interview.steps or []:
        name = str(step.get("name", ""))
        rows[name] = InterviewStepRow(
            step=name,
            type=str(step.get("type", "")),
            prompt=str(step.get("prompt", "")),
        )
        picks[name] = Counter()
    for record in records:
        for answer in record.answers:
            row = rows.get(answer.step)
            if row is None:
                # a step that the Interview no longer has, or the confirmation of an order or a booking.
                continue
            row.answers += 1
            picks[answer.step].update(answer.picks)
            if answer.other:
                row.written += 1
    for name, row in rows.items():
        for text, count in picks[name].most_common():
            row.options.append(InterviewOptionCount(text=text, picks=count))
    return list(rows.values())


def quiz_summary(runs: list[InterviewSession]) -> InterviewQuizSummary:
    """
    Return what a quiz's runs scored.

    :param runs: The runs.
    :returns: How many were graded, passed and failed, and their average score as a percent.
    """
    summary = InterviewQuizSummary()
    percents: list[float] = []
    for run in runs:
        if run.score is None or not run.max_score:
            continue
        summary.graded += 1
        percents.append(100 * run.score / run.max_score)
        if run.passed is True:
            summary.passed += 1
        if run.passed is False:
            summary.failed += 1
    if percents:
        summary.average_percent = round(sum(percents) / len(percents), 1)
    return summary


def order_summary(interview: Interview, records: list[InterviewRecord]) -> InterviewOrderSummary:
    """
    Return what an order's records add up to.

    :param interview: The Interview, whose order settings name the currency.
    :param records: The records of its runs that ended.
    :returns: The number of orders, their total, and each item's quantity and total.
    """
    summary = InterviewOrderSummary(currency=interview.currency)
    items: dict[str, InterviewOrderItem] = {}
    # the records' amounts are decimals, which are added up exactly, and shown as numbers only at the end.
    order_total = Decimal("0")
    item_totals: dict[str, Decimal] = {}
    for record in records:
        if record.order is None:
            continue
        summary.orders += 1
        order_total += record.order.total
        for line in record.order.lines:
            item = items.setdefault(line.item, InterviewOrderItem(item=line.item))
            item.quantity += line.quantity
            item_total = item_totals.get(line.item, Decimal("0"))
            item_totals[line.item] = item_total + line.total
    summary.total = float(round(order_total, 2))
    for name, item in items.items():
        item.total = float(round(item_totals[name], 2))
    summary.items = sorted(items.values(), key=lambda item: item.quantity, reverse=True)
    return summary


def route_rows(records: list[InterviewRecord]) -> list[InterviewRouteRow]:
    """
    Return how many of a triage's records reached each outcome.

    :param records: The records.
    :returns: One row per outcome, most reached first.
    """
    counts: Counter = Counter()
    for record in records:
        if record.outcome:
            counts[(record.outcome, record.route)] += 1
    rows = []
    for (outcome, route), runs in counts.most_common():
        rows.append(InterviewRouteRow(outcome=outcome, route=route, runs=runs))
    return rows


def failure_rows(records: list[InterviewRecord]) -> list[InterviewFailureRow]:
    """
    Return how many of a checklist's records failed each check.

    :param records: The records.
    :returns: One row per check that failed, most failed first.
    """
    counts: Counter = Counter()
    for record in records:
        for failure in record.failures:
            counts[(failure.step, failure.check)] += 1
    rows = []
    for (step, check), failures in counts.most_common():
        rows.append(InterviewFailureRow(step=step, check=check, failures=failures))
    return rows


def llmclient_rows(runs: list[InterviewSession]) -> list[InterviewLLMClientRow]:
    """
    Return how many runs each LLMClient had.

    :param runs: The runs, with their LLMClients.
    :returns: One row per LLMClient, most runs first.
    """
    counts = Counter(str(run.prompt.llmclient.name) for run in runs)  # type: ignore[attr-defined]
    rows = []
    for name, count in counts.most_common():
        rows.append(InterviewLLMClientRow(name=name, runs=count))
    return rows


def build_report(user_profile: UserProfile, interview: Interview, query: InterviewReportQuery) -> InterviewReport:
    """
    Return what an Interview's runs add up to, as a user may see them.

    :param user_profile: The user's profile. They may read the Interview.
    :param interview: The Interview.
    :param query: The range of days.
    :returns: The report.
    """
    scope = report_scope(user_profile, interview)
    runs = list(in_range(visible_runs(user_profile, interview, scope), query))
    records: list[InterviewRecord] = []
    for run in runs:
        record = record_of(run)
        if record is not None:
            records.append(record)
    report = InterviewReport(
        interview_id=interview.pk,
        name=str(interview.name),
        mode=str(interview.mode),
        scope=scope,
        start=query.start,
        end=query.end,
        runs=run_counts(runs, records),
        steps=step_rows(interview, records),
        llmclients=llmclient_rows(runs),
    )
    if interview.mode == InterviewMode.QUIZ:
        report.quiz = quiz_summary(runs)
    if interview.mode == InterviewMode.ORDER:
        report.order = order_summary(interview, records)
    report.routes = route_rows(records)
    report.failures = failure_rows(records)
    return report


###############################################################################
# The runs
###############################################################################
def run_row(run: InterviewSession) -> InterviewRun:
    """
    Return a run, and its record, as the runs page shows it.

    :param run: The run, with its LLMClient.
    :returns: The row.
    """
    row = InterviewRun(
        id=run.pk,
        llmclient=str(run.prompt.llmclient.name),  # type: ignore[attr-defined]
        started_at=run.created_at,  # type: ignore[attr-defined]
        finished_at=run.finished_at,
        status=run.status,  # type: ignore[arg-type]
        attempt=run.attempt,
        score=run.score,
        max_score=run.max_score,
        passed=run.passed,
    )
    record = record_of(run)
    if record is None:
        return row
    row.user = record.user
    for answer in record.answers:
        row.answers.append(
            InterviewRunAnswer(step=answer.step, question=answer.question, picks=answer.picks, other=answer.other)
        )
    if record.order is not None:
        row.order_total = float(record.order.total)
    row.route = record.route
    if record.submission is not None:
        row.submission = record.submission.status
    return row


def build_runs_page(user_profile: UserProfile, interview: Interview, query: InterviewRunsQuery) -> InterviewRunsPage:
    """
    Return a page of an Interview's runs that a user sees, newest first.

    :param user_profile: The user's profile. They may read the Interview.
    :param interview: The Interview.
    :param query: The range, the page's size, and the run before which the page starts.
    :returns: The page, and the cursor of the next one.
    """
    scope = report_scope(user_profile, interview)
    runs = in_range(visible_runs(user_profile, interview, scope), query)
    if query.before is not None:
        runs = runs.filter(pk__lt=query.before)
    # one run more than the page, to learn whether there is a next page.
    window = list(runs.order_by("-pk")[: query.limit + 1])
    has_next_page = len(window) > query.limit
    page_runs = window[: query.limit]
    page = InterviewRunsPage(scope=scope)
    for run in page_runs:
        page.runs.append(run_row(run))
    if has_next_page:
        page.next_cursor = page_runs[-1].pk
    return page


###############################################################################
# The CSV
###############################################################################
def csv_cell(value: object) -> str:
    """
    Return a value as a cell of the CSV, safe to open in a spreadsheet.

    :param value: The value. None is an empty cell.
    :returns: The text of the cell, with an apostrophe before one that a spreadsheet would read as a formula.
    """
    if value is None:
        return ""
    text = str(value)
    if text.startswith(CSV_FORMULA_PREFIXES):
        text = "'" + text
    return text


def answer_cell(answer: InterviewRunAnswer) -> str:
    """
    Return an answer as one cell: the options that the person picked, then what they wrote.

    :param answer: The answer.
    :returns: The picks, separated by :data:`CSV_PICK_SEPARATOR`, and the written answer after them.
    """
    parts = list(answer.picks)
    if answer.other:
        parts.append(answer.other)
    text = CSV_PICK_SEPARATOR.join(parts)
    return text


def runs_csv(user_profile: UserProfile, interview: Interview, query: InterviewReportQuery) -> str:
    """
    Return the CSV of an Interview's runs that a user sees, oldest first: one row per run, one column per step.

    The columns are the run's id, LLMClient, start, end, status, attempt and person, its score, maximum score and
    whether it passed, an order's total, a triage's route and what the submit tool said, then one column per step,
    named after it, in the manifest's order.

    :param user_profile: The user's profile. They may read the Interview.
    :param interview: The Interview.
    :param query: The range of days.
    :returns: The CSV's text.
    """
    scope = report_scope(user_profile, interview)
    runs = in_range(visible_runs(user_profile, interview, scope), query).order_by("pk")
    step_names = []
    for step in interview.steps or []:
        step_names.append(str(step.get("name", "")))
    header = [
        "run",
        "llmclient",
        "started_at",
        "finished_at",
        "status",
        "attempt",
        "user",
        "score",
        "max_score",
        "passed",
        "order_total",
        "route",
        "submission",
    ]
    header.extend(step_names)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(header)
    for run in runs:
        row = run_row(run)
        answers_by_step = {}
        for answer in row.answers:
            answers_by_step[answer.step] = answer_cell(answer)
        finished_at = None
        if row.finished_at is not None:
            finished_at = row.finished_at.isoformat()
        cells = [
            row.id,
            row.llmclient,
            row.started_at.isoformat(),
            finished_at,
            row.status,
            row.attempt,
            row.user,
            row.score,
            row.max_score,
            row.passed,
            row.order_total,
            row.route,
            row.submission,
        ]
        for name in step_names:
            cells.append(answers_by_step.get(name))
        writer.writerow([csv_cell(cell) for cell in cells])
    return output.getvalue()


def csv_filename(interview: Interview, today: Optional[date] = None) -> str:
    """
    Return the name of an Interview's CSV file.

    :param interview: The Interview.
    :param today: The day, or None for today.
    :returns: e.g. ``coffee_order-runs-2026-12-20.csv``.
    """
    day = today or timezone.localdate()
    name = f"{interview.name}-runs-{day.isoformat()}.csv"
    return name


__all__ = [
    "CSV_FORMULA_PREFIXES",
    "build_report",
    "build_runs_page",
    "csv_cell",
    "csv_filename",
    "report_interview",
    "report_scope",
    "runs_csv",
    "visible_runs",
]
