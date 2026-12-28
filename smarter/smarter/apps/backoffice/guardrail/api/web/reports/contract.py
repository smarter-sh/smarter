"""
The contract of the Guardrail reports: the JSON of their api, as Pydantic models.

The web console's Reports page reports on guardrails from these:

- the summary (:class:`GuardrailSummaryReport`): one row per guardrail, with what it caught over a range of days, how
  many of its events await review, and when it last triggered;
- a guardrail's detail (:class:`GuardrailDetailReport`): one guardrail's counts by day or week, and by outcome, stage,
  severity, and the LLMClient or Proxy that it screened;
- the events (:class:`GuardrailEventsPage`): a page of events, newest first, each with its excerpt;
- the review (:class:`GuardrailReviewResult`): the answer to marking events as reviewed.

They count findings, not prompts: a guardrail that finds two things in one prompt records two events. Nothing is
recorded of a prompt that passes, so there is no rate of prompts that triggered. Its api,
:mod:`smarter.apps.backoffice.guardrail.api.web.reports.views`, builds every response from these models. The JSON is
camelCase.

``manage.py export_guardrail_reports_schema`` writes the models' JSON Schema to ``guardrail-reports.schema.json``,
beside this module, from which the web console generates its TypeScript types (``make guardrail-reports-contract``). A
test fails if the committed schema is out of date.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field
from pydantic.json_schema import models_json_schema

from smarter.apps.backoffice.guardrail.contract.models import (
    GuardrailApiAction,
    GuardrailApiCategory,
    GuardrailApiEventDisposition,
    GuardrailApiMode,
    GuardrailApiStage,
    GuardrailApiStrategy,
)
from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.reports.contract import UsageReportModel, UsageScope
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "guardrail-reports.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("guardrail-reports.schema.json")
"""The ``$id`` of the committed JSON Schema."""

DEFAULT_PAGE_SIZE = 50
"""How many events a page has, unless its query says otherwise."""

MAX_PAGE_SIZE = 200
"""The most events that a page may have, and that one request may mark as reviewed."""

MAX_NAME_LENGTH = 255
"""The longest name of a guardrail."""

GuardrailGranularity = Literal["day", "week"]
"""The length of a guardrail report's periods.

Events are kept too briefly for months.
"""

GuardrailSourceKind = Literal["llmclient", "proxy"]
"""What a guardrail screened a prompt of."""

GuardrailReview = Literal["awaiting", "reviewed"]
"""The events list's review filter: the events that await review, or those that were reviewed."""


###############################################################################
# Counts
###############################################################################
class GuardrailEventCounts(UsageReportModel):
    """What a set of events adds up to: ``events`` is its ``findings`` and its ``errors``."""

    events: int = 0
    findings: int = Field(default=0, description="What the guardrails found.")
    errors: int = Field(default=0, description="The times that a guardrail failed to run.")
    blocked: int = Field(
        default=0, description="The events that blocked the prompt, or reply. A failClosed guardrail's errors do too."
    )
    redacted: int = 0
    monitored: int = Field(default=0, description="The findings that a guardrail in monitor mode didn't act on.")


class GuardrailSummaryRow(GuardrailEventCounts):
    """One guardrail, and its events over the range."""

    guardrail_id: Optional[int] = Field(..., description="Its id, or null if it was deleted.")
    name: str = Field(..., description="Its name, which its events keep if it is deleted.")
    category: Optional[GuardrailApiCategory] = Field(..., description="Its category, or null if it was deleted.")
    mode: Optional[GuardrailApiMode] = Field(..., description="Its mode, or null if it was deleted.")
    is_active: Optional[bool] = Field(..., description="Whether it runs, or null if it was deleted.")
    awaiting_review: int = Field(default=0, description="Its events, of any day, that await review.")
    last_event_at: Optional[datetime] = Field(
        default=None, description="Its latest event, of any day, or null if it has none."
    )


class GuardrailSummaryReport(UsageReportModel):
    """Every guardrail that the user may read, those that never triggered too, and the ``totals`` of their events."""

    scope: UsageScope
    start: date
    end: date
    earliest: date = Field(..., description="The first day that a range may have: older events are deleted.")
    awaiting_review: int = Field(..., description="The rows' awaitingReview, added up.")
    totals: GuardrailEventCounts
    guardrails: list[GuardrailSummaryRow] = Field(..., description="The guardrails, by name; deleted ones last.")


###############################################################################
# A guardrail's detail
###############################################################################
class GuardrailDetailPeriod(GuardrailEventCounts):
    """One day's or week's events."""

    start: date = Field(..., description="The period's first day. A week starts on Monday.")


class GuardrailOutcomeRow(GuardrailEventCounts):
    """The events of one outcome."""

    disposition: GuardrailApiEventDisposition


class GuardrailStageRow(GuardrailEventCounts):
    """The events of one stage."""

    stage: GuardrailApiStage


class GuardrailSeverityRow(GuardrailEventCounts):
    """The events of one severity."""

    severity: int


class GuardrailSourceRow(GuardrailEventCounts):
    """The events of one LLMClient or Proxy."""

    kind: Optional[GuardrailSourceKind] = Field(..., description="Null for events whose source was deleted.")
    source_id: Optional[int]
    name: str


class GuardrailDetailReport(UsageReportModel):
    """One guardrail, and its events over a range of days.

    Each breakdown's events add up to the ``totals``.
    """

    scope: UsageScope
    guardrail_id: int
    name: str
    description: str
    category: GuardrailApiCategory
    strategy: GuardrailApiStrategy
    stage: GuardrailApiStage
    action: GuardrailApiAction
    mode: GuardrailApiMode
    severity: int
    is_active: bool
    granularity: GuardrailGranularity
    start: date
    end: date
    earliest: date = Field(..., description="The first day that a range may have: older events are deleted.")
    awaiting_review: int = Field(..., description="Its events, of any day, that await review.")
    last_event_at: Optional[datetime] = Field(..., description="Its latest event, of any day, or null.")
    totals: GuardrailEventCounts
    periods: list[GuardrailDetailPeriod] = Field(..., description="Every period of the range, oldest first.")
    outcomes: list[GuardrailOutcomeRow]
    stages: list[GuardrailStageRow]
    severities: list[GuardrailSeverityRow]
    sources: list[GuardrailSourceRow]


###############################################################################
# Events
###############################################################################
class GuardrailReportEvent(UsageReportModel):
    """One event: what a guardrail did to a prompt or reply."""

    id: int
    created_at: datetime
    guardrail_id: Optional[int] = Field(..., description="The guardrail's id, or null if it was deleted.")
    guardrail_name: str
    source_kind: Optional[GuardrailSourceKind] = Field(..., description="Null if the source was deleted.")
    source_id: Optional[int]
    source_name: str = Field(..., description="The LLMClient's or Proxy's name, or empty.")
    session_key: Optional[str] = Field(..., description="The chat session, or null, e.g. for a Proxy.")
    stage: GuardrailApiStage
    category: GuardrailApiCategory
    strategy: GuardrailApiStrategy
    action: GuardrailApiAction
    mode: GuardrailApiMode
    disposition: GuardrailApiEventDisposition
    severity: int
    confidence: Optional[float]
    excerpt: Optional[str] = Field(..., description="What triggered it, masked for the pii and secrets categories.")
    rationale: Optional[str]
    error: Optional[str] = Field(..., description="Why the guardrail failed to run, if it did.")
    awaiting_review: bool
    can_review: bool = Field(
        ..., description="Whether the user may mark it as reviewed: an administrator of its account, or a superuser."
    )
    reviewed: bool
    reviewed_by: Optional[str] = Field(..., description="The reviewer's username, or null if it isn't known.")
    reviewed_at: Optional[datetime]


class GuardrailEventsPage(UsageReportModel):
    """A page of events, newest first."""

    scope: UsageScope
    awaiting_review: int = Field(..., description="The events that await review, of every page, whatever the filters.")
    events: list[GuardrailReportEvent]
    next_cursor: Optional[int] = Field(..., description="The next page's ``before``, or null on the last page.")


class GuardrailReviewResult(UsageReportModel):
    """The answer to marking events as reviewed."""

    reviewed: int = Field(..., description="The events that weren't reviewed yet, and now are.")
    awaiting_review: int = Field(..., description="The events that still await review.")


###############################################################################
# Requests
###############################################################################
class GuardrailSummaryQuery(UsageReportModel):
    """The query string of the summary."""

    start: Optional[date] = Field(default=None, description="The first day. 30 days up to the end by default.")
    end: Optional[date] = Field(default=None, description="The last day. Today, in UTC, by default.")


class GuardrailDetailQuery(GuardrailSummaryQuery):
    """The query string of a guardrail's detail."""

    granularity: GuardrailGranularity = "day"


class GuardrailEventsQuery(UsageReportModel):
    """The query string of the events."""

    guardrail: Optional[int] = Field(default=None, description="Only this guardrail's, by id.")
    deleted_guardrail: Optional[str] = Field(
        default=None, max_length=MAX_NAME_LENGTH, description="Only those of deleted guardrails of this name."
    )
    llmclient: Optional[int] = Field(default=None, description="Only this LLMClient's, by id.")
    proxy: Optional[int] = Field(default=None, description="Only this Proxy's, by id.")
    category: Optional[GuardrailApiCategory] = None
    disposition: Optional[GuardrailApiEventDisposition] = None
    review: Optional[GuardrailReview] = None
    before: Optional[int] = Field(default=None, description="The previous page's nextCursor.")
    limit: int = Field(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)


class GuardrailReviewRequest(UsageReportModel):
    """The body of a request to mark events as reviewed."""

    event_ids: list[int] = Field(..., min_length=1, max_length=MAX_PAGE_SIZE)


###############################################################################
# JSON Schema
###############################################################################
RESPONSE_MODELS: tuple[type[BaseModel], ...] = (
    GuardrailSummaryReport,
    GuardrailDetailReport,
    GuardrailEventsPage,
    GuardrailReviewResult,
)
"""The api's responses."""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (
    GuardrailSummaryQuery,
    GuardrailDetailQuery,
    GuardrailEventsQuery,
    GuardrailReviewRequest,
)
"""The api's requests."""


def contract_schema() -> SmarterDictType:
    """
    Return the contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model.

    :returns: The schema.
    """
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter guardrail reports api contract",
        description=(
            "The requests and responses of the guardrail reports: the summary, a guardrail's detail, the events and "
            "their review. Generated from smarter.apps.backoffice.guardrail.api.web.reports.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the contract's JSON Schema, as the text of ``guardrail-reports.schema.json``.

    :returns: The schema, as indented JSON with sorted keys and a final newline.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "GuardrailDetailPeriod",
    "GuardrailDetailQuery",
    "GuardrailDetailReport",
    "GuardrailEventCounts",
    "GuardrailEventsPage",
    "GuardrailEventsQuery",
    "GuardrailGranularity",
    "GuardrailOutcomeRow",
    "GuardrailReportEvent",
    "GuardrailReview",
    "GuardrailReviewRequest",
    "GuardrailReviewResult",
    "GuardrailSeverityRow",
    "GuardrailSourceKind",
    "GuardrailSourceRow",
    "GuardrailStageRow",
    "GuardrailSummaryQuery",
    "GuardrailSummaryReport",
    "GuardrailSummaryRow",
    "contract_schema",
    "contract_schema_json",
]
