"""
The contract of the resource usage reports: the JSON of their api, as Pydantic models.

LLMClients, Smarter API keys, CustomDomains, Extensions, LLM tools (plugins), MCPClients, Vectorsearches and
Vectorstores share one set of reports, built by :mod:`smarter.apps.core.account.reports.engine.usage` from what Smarter records anyway: the journal's entries and the
charges. Each resource has three:

- a usage report (:class:`ResourceUsageReport`): its requests, errors, calls, tokens and cost per day, week, month or
  year, and who and what used it;
- a history (:class:`ResourceHistoryPage`): its requests, newest first, a page at a time;
- a summary of every resource of its kind that the user may read (:class:`ResourceUsageSummary`), with the ones that
  nobody used, and when each was last used.

Every kind's reports have the same JSON, so that the web console renders them with the same components. A report's
``breakdowns`` names the breakdowns that apply to its kind; the others are empty. The JSON is camelCase.

``manage.py export_resource_usage_schema`` writes the models' JSON Schema to ``resource-usage.schema.json``, beside
this module, from which the web console generates its TypeScript types (``make resource-usage-contract``). A test
fails if the committed schema is out of date.

It imports nothing of Django, so that the schema can be generated from it alone.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field
from pydantic.json_schema import models_json_schema

from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.reports.contract import (
    NO_API_KEY,
    Granularity,
    UsageReportModel,
    UsageScope,
)
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "resource-usage.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("resource-usage.schema.json")

HISTORY_PAGE_SIZE = 50
"""The requests of a history page, by default."""

MAX_HISTORY_PAGE_SIZE = 200
"""The most requests that a history page may have."""

ReportKind = Literal[
    "llmclient", "apikey", "customdomain", "extension", "llmtool", "mcpclient", "vectorsearch", "vectorstore"
]
"""The kinds of resource that these reports cover.

``llmtool`` is a plugin, e.g. a SQL, API or static plugin.
"""

RESOURCE_ID_DESCRIPTION = (
    "The resource's identifier in the reports' urls: its id, or an API key's key id, or an Extension's slug."
)
"""The description of a report's ``resourceId``."""

Breakdown = Literal["users", "apiKeys", "accounts", "models", "providers", "sources", "tools", "commands", "statuses"]
"""The breakdowns of a usage report, by the name of their field."""


class ResourceUsageTotals(UsageReportModel):
    """
    The usage of a set of requests.

    ``requests`` and ``errors`` are journal entries: for an LLMClient, an API key or a CustomDomain, the requests
    that were sent to it; for a tool, the requests whose LLM called it. ``calls`` and the tokens are charges: an LLM
    call each, a guardrail's included, or for a tool, one call of the tool, with the tokens of the LLM call that
    called it.

    In the breakdowns that only charges know of (models, providers, sources and tools), ``requests`` counts the
    journal entries whose keys the charges carry, and ``errors`` is 0. A guardrail's check is journaled as an entry
    of its own, so a guardrail's calls count its checks.
    """

    requests: int = Field(default=0, description="The journaled requests.")
    errors: int = Field(default=0, description="The requests that failed: a status of 400 or more.")
    calls: int = Field(default=0, description="The LLM calls, or a tool's calls.")
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float = Field(default=0.0, description="The cost of the tokens, in USD, at Smarter's LLM prices.")
    unpriced_calls: int = Field(
        default=0, description="The calls whose model has no LLM price, and whose cost is therefore 0."
    )


class ResourceUsagePeriod(ResourceUsageTotals):
    """The usage of one day, week, month or year."""

    start: date = Field(..., description="The period's first day.")
    end: date = Field(..., description="The period's last day.")


class ResourceUsageUser(ResourceUsageTotals):
    """One user's usage over the report's range."""

    user_profile_id: Optional[int] = Field(
        ..., description="The user's profile id, or null for the usage that no user can be named for."
    )
    username: str = Field(
        ...,
        description=(
            "The user's username, or '(not attributed)' for the usage that no user can be named for: anonymous "
            "requests, calls that weren't journaled, and deleted users, so that the users add up to the totals."
        ),
    )


class ResourceUsageApiKey(ResourceUsageTotals):
    """One Smarter API key's usage over the report's range."""

    key_id: Optional[str] = Field(
        ..., description="The key's public identifier, or null for the usage that no key can be named for."
    )
    name: str = Field(
        ...,
        description=(
            "The key's name; '(not attributed)' for the usage that no key can be named for, requests without a key "
            "and calls that weren't journaled, so that the keys add up to the totals."
        ),
    )


class ResourceUsageAccount(ResourceUsageTotals):
    """One account's usage over the report's range."""

    account_id: Optional[int] = Field(
        ..., description="The account's id, or null for the usage that no account can be named for."
    )
    account_number: str = Field(..., description="The account's number, or empty for the unattributed usage.")
    name: str = Field(
        ...,
        description=(
            "The account's company name; '(not attributed)' for the usage that no account can be named for: anonymous "
            "requests, deleted accounts and calls that weren't journaled, so that the accounts add up to the totals."
        ),
    )


class ResourceUsageLlmModel(ResourceUsageTotals):
    """One LLM model's usage over the report's range."""

    model: str = Field(
        ...,
        description=(
            "The model that answered, or empty if the provider named none; '(not attributed)' for the calls that no "
            "model can be named for, so that the models' calls, tokens and cost add up to the totals. A request that "
            "called two models counts in both, so their requests don't."
        ),
    )


class ResourceUsageRelated(ResourceUsageTotals):
    """
    The usage of another resource that took part in the requests: a Provider, a source or a tool.

    A source is the LLMClient, Proxy or Guardrail that made an LLM call. A tool is a plugin, an MCPClient, an
    Extension or a Vectorsearch that an LLM called during the requests: its ``calls`` are its own calls.
    """

    kind: str = Field(
        ...,
        description=(
            "The resource's kind, as its record locator names it: llmclient, proxy, guardrail, provider, pluginmeta "
            "(a plugin), mcpclient, extension or vectorsearch; empty for the unattributed calls."
        ),
    )
    id: Optional[int] = Field(
        ..., description="The resource's id, or null if it was deleted, or for the unattributed calls."
    )
    name: str = Field(
        ...,
        description=(
            "The resource's name, or empty if it was deleted; '(not attributed)' for the calls that no Provider or "
            "source can be named for, e.g. those that weren't journaled, so that their calls, tokens and cost add up "
            "to the totals."
        ),
    )


class ResourceUsageCommand(UsageReportModel):
    """The requests of one journal command, e.g. a cli's ``apply`` of an LLMClient manifest."""

    thing: str = Field(..., description="The kind of thing that the request was about, e.g. LLMClient.")
    command: str = Field(..., description="The command, e.g. prompt, apply or get.")
    requests: int
    errors: int


class ResourceUsageStatus(UsageReportModel):
    """The failed requests of one HTTP status."""

    status: int
    requests: int


class ResourceUsageQuery(UsageReportModel):
    """The report that a request asks for: its query string."""

    granularity: Granularity = "day"
    start: Optional[date] = Field(default=None, description="The range's first day. By default, from the granularity.")
    end: Optional[date] = Field(default=None, description="The range's last day. By default, today.")
    user: Optional[int] = Field(default=None, description="Only the requests of the user with this profile id.")
    api_key: Optional[str] = Field(
        default=None,
        description=f"Only the requests of the API key with this key id, or '{NO_API_KEY}' for those without one.",
    )


class ResourceUsageReport(UsageReportModel):
    """
    A resource's usage report: its totals, one row per period, oldest first, and its breakdowns.

    A superuser's unfiltered calls, tokens and cost count every charge that the resource ever had, journaled or not,
    as budgets do. Everything else counts the journaled requests, for as long as the journal keeps them.

    periods, totals, and every breakdown but users and apiKeys are filtered by both user and apiKey. users is
    filtered by apiKey only, and apiKeys by user only, so that each lists every choice that the other filter leaves.
    Each breakdown is costliest first. ``breakdowns`` names those that apply to the resource's kind.
    """

    kind: ReportKind
    resource_id: str = Field(..., description=RESOURCE_ID_DESCRIPTION)
    resource_name: str
    granularity: Granularity
    start: date
    end: date
    user: Optional[int]
    api_key: Optional[str]
    scope: UsageScope
    breakdowns: list[Breakdown]
    totals: ResourceUsageTotals
    periods: list[ResourceUsagePeriod]
    users: list[ResourceUsageUser]
    api_keys: list[ResourceUsageApiKey]
    accounts: list[ResourceUsageAccount]
    models: list[ResourceUsageLlmModel]
    providers: list[ResourceUsageRelated]
    sources: list[ResourceUsageRelated]
    tools: list[ResourceUsageRelated]
    commands: list[ResourceUsageCommand]
    statuses: list[ResourceUsageStatus]


class ResourceHistoryQuery(UsageReportModel):
    """The page of a resource's history that a request asks for: its query string."""

    before: Optional[str] = Field(
        default=None,
        description="The nextCursor of the previous page, for the requests before it. By default, the newest.",
    )
    limit: int = Field(default=HISTORY_PAGE_SIZE, ge=1, le=MAX_HISTORY_PAGE_SIZE)
    user: Optional[int] = Field(default=None, description="Only the requests of the user with this profile id.")
    api_key: Optional[str] = Field(
        default=None,
        description=f"Only the requests of the API key with this key id, or '{NO_API_KEY}' for those without one.",
    )
    errors_only: bool = Field(default=False, description="Only the requests that failed: a status of 400 or more.")


class ResourceHistoryEntry(UsageReportModel):
    """One request: a journal entry, and the calls that it was charged for."""

    id: str = Field(..., description="The key of the request's journal entry.")
    created_at: datetime = Field(..., description="When the request ended, in UTC.")
    user_profile_id: Optional[int] = Field(..., description="The caller's profile id, or null if there is none.")
    username: str
    key_id: Optional[str] = Field(..., description="The API key's public identifier, or null for none.")
    key_name: str
    thing: str = Field(..., description="The kind of thing that the request was about, e.g. LLMClient.")
    command: str = Field(..., description="The command, e.g. prompt or apply.")
    status: int = Field(..., description="The HTTP status of the response.")
    target_kind: str = Field(
        ..., description="The kind of the resource that the request was sent to, e.g. llmclient, or empty."
    )
    target_name: str = Field(..., description="That resource's name, or empty.")
    model: str = Field(..., description="The LLM model of the request's calls, or empty.")
    calls: int = Field(..., description="The request's LLM calls, or its calls of the tool.")
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost: float = Field(..., description="In USD.")


class ResourceHistoryPage(UsageReportModel):
    """A page of a resource's history, newest first."""

    kind: ReportKind
    resource_id: str = Field(..., description=RESOURCE_ID_DESCRIPTION)
    resource_name: str
    scope: UsageScope
    entries: list[ResourceHistoryEntry]
    next_cursor: Optional[str] = Field(..., description="The cursor of the next page, or null on the last page.")


class ResourceSummaryQuery(UsageReportModel):
    """The summary that a request asks for: its query string."""

    granularity: Granularity = Field(default="month", description="Only the default range: the last 12 months.")
    start: Optional[date] = Field(default=None, description="The range's first day. By default, from the granularity.")
    end: Optional[date] = Field(default=None, description="The range's last day. By default, today.")


class ResourceSummaryRow(ResourceUsageTotals):
    """One resource's usage over the summary's range."""

    resource_id: str = Field(..., description=RESOURCE_ID_DESCRIPTION)
    name: str
    last_used_at: Optional[datetime] = Field(
        ...,
        description=(
            "When the resource was last used, in any range, as far back as the journal and the charges go; null if "
            "it never was, or not since then."
        ),
    )


class ResourceUsageSummary(UsageReportModel):
    """
    The usage of every resource of a kind that the user may read, the costliest first, then the most used.

    It lists the resources that nobody used in the range too, with zeros, so that unused ones can be found.
    """

    kind: ReportKind
    start: date
    end: date
    scope: UsageScope
    totals: ResourceUsageTotals
    resources: list[ResourceSummaryRow]


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (ResourceUsageReport, ResourceHistoryPage, ResourceUsageSummary)
"""The api's responses, whose schemas describe what the api sends.

Their dependencies are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (ResourceUsageQuery, ResourceHistoryQuery, ResourceSummaryQuery)
"""The api's requests."""


def contract_schema() -> SmarterDictType:
    """The contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model."""
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter resource usage api contract",
        description=(
            "The requests and responses of the usage reports of LLMClients, API keys, CustomDomains, Extensions, LLM "
            "tools and MCPClients. Generated from smarter.lib.reports.engine.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """The contract's JSON Schema, as the text of ``resource-usage.schema.json``."""
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "HISTORY_PAGE_SIZE",
    "MAX_HISTORY_PAGE_SIZE",
    "RESOURCE_ID_DESCRIPTION",
    "NO_API_KEY",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "Breakdown",
    "ReportKind",
    "ResourceHistoryEntry",
    "ResourceHistoryPage",
    "ResourceHistoryQuery",
    "ResourceSummaryQuery",
    "ResourceSummaryRow",
    "ResourceUsageAccount",
    "ResourceUsageApiKey",
    "ResourceUsageCommand",
    "ResourceUsageLlmModel",
    "ResourceUsagePeriod",
    "ResourceUsageQuery",
    "ResourceUsageRelated",
    "ResourceUsageReport",
    "ResourceUsageStatus",
    "ResourceUsageSummary",
    "ResourceUsageTotals",
    "ResourceUsageUser",
    "contract_schema",
    "contract_schema_json",
]
