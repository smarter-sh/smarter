"""
The contract of the Interview reports: the JSON of their api, as Pydantic models.

An Interview's Reports tab, in the web console's list of Interviews, reports on its runs from these:

- the report (:class:`InterviewReport`): how many runs started, finished, timed out and were submitted, and what the
  records of the runs that ended add up to: each step's answers, a quiz's scores, an order's items and total, a triage's
  routes and a checklist's failures;
- the runs (:class:`InterviewRunsPage`): a page of runs, newest first, each with its record.

The CSV of the runs is a file, not JSON, so it has no model here: see
:func:`smarter.apps.frontoffice.interview.reports.csv_export.runs_csv`.

Its api, :mod:`smarter.apps.frontoffice.interview.api.web.reports.views`, builds every response from these models. The
JSON is camelCase.

``manage.py export_interview_reports_schema`` writes the models' JSON Schema to ``interview-reports.schema.json``,
beside this module, from which the web console generates its TypeScript types (``make interview-reports-contract``). A
test fails if the committed schema is out of date.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import Field
from pydantic.json_schema import models_json_schema

from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.reports.contract import UsageReportModel
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "interview-reports.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("interview-reports.schema.json")

DEFAULT_PAGE_SIZE = 50
"""How many runs a page has, unless its query says otherwise."""

MAX_PAGE_SIZE = 200
"""The most runs that a page may have."""

InterviewReportScope = Literal["all", "interview", "llmclients"]
"""Whose runs a user sees: every run (a superuser, or the Interview's owner), or only the runs of their own LLMClients.

``interview`` is the Interview's owner, who sees the runs of every LLMClient that uses it. ``llmclients`` is someone who
uses an Interview that they don't own, who sees the runs of their own LLMClients only.
"""

InterviewRunStatus = Literal["in_progress", "finished", "timed_out"]
"""Where a run is.

See :class:`smarter.apps.frontoffice.interview.models.InterviewSession.Statuses`.
"""


###############################################################################
# Queries
###############################################################################
class InterviewReportQuery(UsageReportModel):
    """The query string of the report and the CSV: the range of days of the runs' start.

    Each end is optional.
    """

    start: Optional[date] = Field(default=None, description="The first day, or none for the first run.")
    end: Optional[date] = Field(default=None, description="The last day, or none for today.")


class InterviewRunsQuery(InterviewReportQuery):
    """The query string of a page of runs: the range, the page's size, and the run before which it starts."""

    before: Optional[int] = Field(default=None, description="The previous page's nextCursor: the runs before this id.")
    limit: int = Field(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE, description="How many runs the page has.")


###############################################################################
# The report
###############################################################################
class InterviewRunCounts(UsageReportModel):
    """How many runs there were, by where they are, and what their submit tool said."""

    started: int = Field(default=0, description="Every run of the range.")
    in_progress: int = Field(default=0, description="The runs that wait for an answer.")
    finished: int = 0
    timed_out: int = Field(default=0, description="The quiz runs that ran out of time.")
    submitted: int = Field(default=0, description="The records that the submit tool accepted.")
    rejected: int = Field(default=0, description="The records that the submit tool refused.")


class InterviewOptionCount(UsageReportModel):
    """How many people picked an option."""

    text: str = Field(..., description="The option, as the person saw it.")
    picks: int = 0


class InterviewStepRow(UsageReportModel):
    """What the records say about one step."""

    step: str = Field(..., description="The step's name.")
    type: str = Field(..., description="The step's type, e.g. multipleChoice.")
    prompt: str = Field(..., description="The step's question, as its manifest writes it.")
    answers: int = Field(default=0, description="The records that answer it.")
    options: list[InterviewOptionCount] = Field(
        default_factory=list, description="Each option that was picked, most picked first."
    )
    written: int = Field(default=0, description="The answers that the person wrote: a field, a text, a note.")


class InterviewQuizSummary(UsageReportModel):
    """What a quiz's ended runs scored."""

    graded: int = Field(default=0, description="The runs with a score.")
    passed: int = 0
    failed: int = 0
    average_percent: Optional[float] = Field(
        default=None, description="The average score, as a percent of the points of the steps that each run asked."
    )


class InterviewOrderItem(UsageReportModel):
    """One item of an order's menu, over every order."""

    item: str
    quantity: int = 0
    total: float = 0.0


class InterviewOrderSummary(UsageReportModel):
    """What the orders add up to."""

    currency: str = Field(..., description="The ISO 4217 code of the prices.")
    orders: int = 0
    total: float = Field(default=0.0, description="The sum of the orders' totals.")
    items: list[InterviewOrderItem] = Field(default_factory=list, description="Each item, most ordered first.")


class InterviewRouteRow(UsageReportModel):
    """How many of a triage's runs reached an outcome."""

    outcome: str = Field(..., description="The name of the outcome step.")
    route: str = Field(default="", description="The outcome's route.")
    runs: int = 0


class InterviewFailureRow(UsageReportModel):
    """How many of a checklist's runs failed a check."""

    step: str = Field(..., description="The check's name.")
    check: str = Field(..., description="What it checks.")
    failures: int = 0


class InterviewLLMClientRow(UsageReportModel):
    """How many runs an LLMClient had."""

    name: str
    runs: int = 0


class InterviewReport(UsageReportModel):
    """What an Interview's runs add up to, over a range of days."""

    interview_id: int
    name: str
    mode: str = Field(..., description="The Interview's mode, e.g. quiz.")
    scope: InterviewReportScope
    start: Optional[date] = None
    end: Optional[date] = None
    runs: InterviewRunCounts
    steps: list[InterviewStepRow] = Field(
        default_factory=list, description="Each step, in the manifest's order, from the records of the runs that ended."
    )
    quiz: Optional[InterviewQuizSummary] = Field(default=None, description="A quiz's scores.")
    order: Optional[InterviewOrderSummary] = Field(default=None, description="An order's items and total.")
    routes: list[InterviewRouteRow] = Field(
        default_factory=list, description="A triage's outcomes, most reached first."
    )
    failures: list[InterviewFailureRow] = Field(
        default_factory=list, description="A checklist's failed checks, most failed first."
    )
    llmclients: list[InterviewLLMClientRow] = Field(
        default_factory=list, description="The LLMClients that ran it, most runs first."
    )


###############################################################################
# The runs
###############################################################################
class InterviewRunAnswer(UsageReportModel):
    """The answer to one step, as the run's record keeps it."""

    step: str
    question: str = Field(..., description="The question, as the person saw it.")
    picks: list[str] = Field(default_factory=list, description="The options that the person picked.")
    other: str = Field(default="", description="What the person wrote.")
    value: str = Field(
        default="",
        description=(
            "A field's typed value, as text: an address on one line, sorted into its parts by the LLM, or a date and "
            "time as ISO 8601 with its offset from UTC. Empty for any other answer."
        ),
    )


class InterviewRun(UsageReportModel):
    """One run, and its record."""

    id: int
    llmclient: str = Field(..., description="The name of the LLMClient that ran it.")
    started_at: datetime
    finished_at: Optional[datetime] = None
    status: InterviewRunStatus
    attempt: int = Field(..., description="Which of the person's runs this is, from 1.")
    user: str = Field(
        default="",
        description="The hash that stands for a signed-in person on the LLMClient, or empty for an anonymous one.",
    )
    score: Optional[float] = None
    max_score: Optional[float] = None
    passed: Optional[bool] = None
    answers: list[InterviewRunAnswer] = Field(default_factory=list, description="Empty until the run ends.")
    order_total: Optional[float] = Field(default=None, description="An order's total.")
    route: str = Field(default="", description="A triage's route.")
    submission: str = Field(default="", description="What the submit tool said: accepted, rejected, or empty.")


class InterviewRunsPage(UsageReportModel):
    """A page of an Interview's runs, newest first."""

    scope: InterviewReportScope
    runs: list[InterviewRun] = Field(default_factory=list)
    next_cursor: Optional[int] = Field(default=None, description="The before of the next page, or null for the last.")


RESPONSE_MODELS: tuple[type[UsageReportModel], ...] = (InterviewReport, InterviewRunsPage)
"""The api's responses."""

REQUEST_MODELS: tuple[type[UsageReportModel], ...] = (InterviewReportQuery, InterviewRunsQuery)
"""The api's requests."""


def contract_schema() -> SmarterDictType:
    """
    Generate the JSON Schema (draft 2020-12) of the api's requests and responses.

    :returns: The schema, with one definition, in ``$defs``, for each model.
    """
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter Interview reports api contract",
        description=(
            "The requests and responses of the Interview reports: an Interview's report and a page of its runs. "
            "Generated from smarter.apps.frontoffice.interview.api.web.reports.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Generate the text of ``interview-reports.schema.json``, the committed JSON Schema of the contract.

    :returns: The schema as indented JSON with sorted keys, which ends in a newline, so that the file changes only when
        a model does.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "InterviewFailureRow",
    "InterviewLLMClientRow",
    "InterviewOptionCount",
    "InterviewOrderItem",
    "InterviewOrderSummary",
    "InterviewQuizSummary",
    "InterviewReport",
    "InterviewReportQuery",
    "InterviewReportScope",
    "InterviewRouteRow",
    "InterviewRun",
    "InterviewRunAnswer",
    "InterviewRunCounts",
    "InterviewRunStatus",
    "InterviewRunsPage",
    "InterviewRunsQuery",
    "InterviewStepRow",
    "contract_schema",
    "contract_schema_json",
]
