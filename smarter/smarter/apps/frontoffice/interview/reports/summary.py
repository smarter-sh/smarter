"""
What an Interview's runs add up to: the report that the web console's Interview reports page shows.

:func:`build_report` counts the runs by status (:func:`run_counts`), and tallies each step's answers: how often each
option was picked, and how many answers were written (:func:`step_rows`). Then it adds what the mode has: a quiz's
scores and pass rate (:func:`quiz_summary`), an order's items and revenue (:func:`order_summary`), a triage's routes
(:func:`route_rows`), and a checklist's failed checks (:func:`failure_rows`), and the runs of each LLMClient
(:func:`llmclient_rows`).

The tallies read each run's record, which Smarter saves when the run ends, so they count the runs that ended. A run in
progress counts only in the number of runs.
"""

from collections import Counter
from decimal import Decimal

from smarter.apps.core.account.models import UserProfile
from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    InterviewFailureRow,
    InterviewLLMClientRow,
    InterviewOptionCount,
    InterviewOrderItem,
    InterviewOrderSummary,
    InterviewQuizSummary,
    InterviewReport,
    InterviewReportQuery,
    InterviewRouteRow,
    InterviewRunCounts,
    InterviewStepRow,
)
from smarter.apps.frontoffice.interview.models import (
    Interview,
    InterviewMode,
    InterviewSession,
)
from smarter.apps.frontoffice.interview.modes import InterviewRecord
from smarter.apps.frontoffice.interview.reports.scope import (
    in_range,
    record_of,
    report_scope,
    visible_runs,
)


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


__all__ = [
    "run_counts",
    "step_rows",
    "quiz_summary",
    "order_summary",
    "route_rows",
    "failure_rows",
    "llmclient_rows",
    "build_report",
]
