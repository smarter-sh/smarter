"""
The Interview reports: what an Interview's runs add up to, a page of its runs, and their CSV.

The web console's Interview reports api, :mod:`smarter.apps.frontoffice.interview.api.web.reports.views`, answers from these
functions. Each run's answers are in its record, :attr:`~smarter.apps.frontoffice.interview.models.InterviewSession.result`, which
Smarter saves when the run ends, so the steps' tallies count the runs that ended. A run in progress counts only in
``runs``.

**Who sees which runs.** A run belongs to the chat session of an LLMClient, and its answers belong to the person who
gave them. So a user sees the runs of an Interview as follows:

- a superuser sees every run;
- the Interview's owner sees the runs of every LLMClient that uses it;
- anyone else who may read the Interview sees the runs of the LLMClients that they own;
- anyone who may not read the Interview sees nothing: the api answers 404.

Answers can hold personal data, e.g. an email address that a field asked for. Nothing of a run is ever logged.

Its modules:

- :mod:`~smarter.apps.frontoffice.interview.reports.const`: the CSV's constants.
- :mod:`~smarter.apps.frontoffice.interview.reports.scope`: which runs a user sees, and how a run's record is read.
- :mod:`~smarter.apps.frontoffice.interview.reports.summary`: what the runs add up to.
- :mod:`~smarter.apps.frontoffice.interview.reports.runs`: a page of the runs.
- :mod:`~smarter.apps.frontoffice.interview.reports.csv_export`: the runs as a CSV file.

Every public name is imported here too, so that callers import from ``smarter.apps.frontoffice.interview.reports``.
"""

from smarter.apps.frontoffice.interview.reports.const import (
    CSV_FORMULA_PREFIXES,
    CSV_PICK_SEPARATOR,
)
from smarter.apps.frontoffice.interview.reports.csv_export import (
    answer_cell,
    csv_cell,
    csv_filename,
    runs_csv,
)
from smarter.apps.frontoffice.interview.reports.runs import (
    build_runs_page,
    run_row,
)
from smarter.apps.frontoffice.interview.reports.scope import (
    in_range,
    record_of,
    report_interview,
    report_scope,
    visible_runs,
)
from smarter.apps.frontoffice.interview.reports.summary import (
    build_report,
    failure_rows,
    llmclient_rows,
    order_summary,
    quiz_summary,
    route_rows,
    run_counts,
    step_rows,
)

__all__ = [
    "CSV_FORMULA_PREFIXES",
    "CSV_PICK_SEPARATOR",
    "answer_cell",
    "build_report",
    "build_runs_page",
    "csv_cell",
    "csv_filename",
    "failure_rows",
    "in_range",
    "llmclient_rows",
    "order_summary",
    "quiz_summary",
    "record_of",
    "report_interview",
    "report_scope",
    "route_rows",
    "run_counts",
    "run_row",
    "runs_csv",
    "step_rows",
    "visible_runs",
]
