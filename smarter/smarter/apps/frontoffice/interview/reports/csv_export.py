"""
An Interview's runs as a CSV file, which the web console downloads.

:func:`runs_csv` writes one row per run, oldest first, and one column per step after the run's own columns. Each answer
is one cell (:func:`answer_cell`): the options that the person picked, then a field's typed value, or else their words.
:func:`csv_filename` names the file after the Interview and the day.

Every cell goes through :func:`csv_cell`, which defuses a cell that a spreadsheet would run as a formula: see
:data:`~smarter.apps.frontoffice.interview.reports.const.CSV_FORMULA_PREFIXES`.
"""

import csv
import io
from datetime import date
from typing import Optional

from django.utils import timezone

from smarter.apps.core.account.models import UserProfile
from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    InterviewReportQuery,
    InterviewRunAnswer,
)
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.interview.reports.const import (
    CSV_FORMULA_PREFIXES,
    CSV_PICK_SEPARATOR,
)
from smarter.apps.frontoffice.interview.reports.runs import run_row
from smarter.apps.frontoffice.interview.reports.scope import (
    in_range,
    report_scope,
    visible_runs,
)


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

    A field whose format has a typed value shows the value in place of the person's words, so that a spreadsheet
    reads every answer to the step in one form: e.g. every date and time as ISO 8601.

    :param answer: The answer.
    :returns: The picks, separated by :data:`~smarter.apps.frontoffice.interview.reports.const.CSV_PICK_SEPARATOR`, and the
        typed value or the written answer after them.
    """
    parts = list(answer.picks)
    if answer.value:
        parts.append(answer.value)
    elif answer.other:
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


__all__ = ["csv_cell", "answer_cell", "runs_csv", "csv_filename"]
