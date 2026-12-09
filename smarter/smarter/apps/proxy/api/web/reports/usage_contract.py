"""
The contract of a Proxy's usage reports and its history: the JSON of their apis, as Pydantic models.

A Proxy's Usage tab in the web console reports the requests that the Proxy forwarded, their tokens and their cost,
per day, week, month or year, for everyone that the user may see, one user, or one Smarter API key. Its api,
:mod:`smarter.apps.proxy.api.web.reports.usage`, builds every response from these models, and so does its History
tab's api, :mod:`smarter.apps.proxy.api.web.reports.history`, which pages through the Proxy's requests, newest
first. The JSON is camelCase.

``manage.py export_proxy_usage_schema`` writes the models' JSON Schema to ``proxy-usage.schema.json``, beside
this module, from which the web console generates its TypeScript types (``make proxy-usage-contract``). A test
fails if the committed schema is out of date.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from pydantic.json_schema import models_json_schema

from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "proxy-usage.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("proxy-usage.schema.json")

Granularity = Literal["day", "week", "month", "year"]
"""The length of a report's periods.

A week starts on Monday.
"""

UsageScope = Literal["all", "account", "own"]
"""Whose requests a user may see: everyone's (a superuser), their account's (an account administrator), or their.

own.
"""

NO_API_KEY = "none"
"""The apiKey filter of the requests that no Smarter API key sent, e.g. from the web console's Prompt Passthrough.

page.
"""


class ProxyUsageModel(BaseModel):
    """The base class of the contract's models: camelCase JSON, and no fields that a model doesn't define."""

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        # a response always has every field, so the schema, and the TypeScript types generated
        # from it, mark the fields that have defaults as required too.
        json_schema_serialization_defaults_required=True,
    )

    def to_json(self) -> SmarterDictType:
        """The model as the api returns it."""
        return self.model_dump(mode="json")


class ProxyUsageTotals(ProxyUsageModel):
    """The usage of a set of requests."""

    requests: int = 0
    errors: int = Field(0, description="The requests that failed: an HTTP status of 400 or more.")
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float = Field(0.0, description="The cost of the tokens, in USD.")


class ProxyUsagePeriod(ProxyUsageTotals):
    """The usage of one day, week, month or year."""

    start: date = Field(..., description="The period's first day.")
    end: date = Field(..., description="The period's last day.")


class ProxyUsageUser(ProxyUsageTotals):
    """One user's usage over the report's range."""

    user_profile_id: Optional[int] = Field(..., description="The user's profile id, or null if it was deleted.")
    username: str


class ProxyUsageApiKey(ProxyUsageTotals):
    """One Smarter API key's usage over the report's range."""

    key_id: Optional[str] = Field(..., description="The key's public identifier, or null for requests without a key.")
    name: str = Field(..., description="The key's name, or empty for requests without a key.")


class ProxyUsageAccount(ProxyUsageTotals):
    """One account's usage over the report's range."""

    account_id: int
    account_number: str
    name: str = Field(..., description="The account's company name.")


class ProxyUsageLlmModel(ProxyUsageTotals):
    """One LLM model's usage over the report's range."""

    model: str = Field(..., description="The model that answered, or empty for requests that no model answered.")


class ProxyUsagePath(ProxyUsageTotals):
    """The usage of one path of the provider's api over the report's range."""

    method: str = Field(..., description="The HTTP method, e.g. POST.")
    path: str = Field(..., description="The path, relative to the Proxy's base URL, e.g. chat/completions.")


class ProxyUsageStatus(ProxyUsageModel):
    """The requests that failed with one HTTP status over the report's range."""

    status: int = Field(..., description="The provider's HTTP status, or the Proxy's own, e.g. 402 for a budget.")
    requests: int


class ProxyUsageQuery(ProxyUsageModel):
    """The report that a request asks for: its query string."""

    granularity: Granularity = "day"
    start: Optional[date] = Field(default=None, description="The range's first day. By default, from the granularity.")
    end: Optional[date] = Field(default=None, description="The range's last day. By default, today.")
    user: Optional[int] = Field(default=None, description="Only the requests of the user with this profile id.")
    api_key: Optional[str] = Field(
        default=None,
        description=f"Only the requests of the API key with this key id, or '{NO_API_KEY}' for those without one.",
    )


class ProxyUsageReport(ProxyUsageModel):
    """
    A Proxy's usage report: its totals, one row per period, oldest first, and the usage of each user, API key,.

    account, model and path, and the failed requests of each status.

    periods, totals, accounts, models, paths and statuses are filtered by both user and apiKey. users is filtered by
    apiKey only, and apiKeys by user only, so that each lists every choice that the other filter leaves. Each
    breakdown is costliest first; statuses are the most frequent first.
    """

    proxy_id: int
    proxy_name: str
    granularity: Granularity
    start: date
    end: date
    user: Optional[int]
    api_key: Optional[str]
    scope: UsageScope
    totals: ProxyUsageTotals
    periods: list[ProxyUsagePeriod]
    users: list[ProxyUsageUser]
    api_keys: list[ProxyUsageApiKey]
    accounts: list[ProxyUsageAccount]
    models: list[ProxyUsageLlmModel]
    paths: list[ProxyUsagePath]
    statuses: list[ProxyUsageStatus]


HISTORY_PAGE_SIZE = 50
"""The requests of a page of a Proxy's history, by default."""

MAX_HISTORY_PAGE_SIZE = 200
"""The most requests of a page of a Proxy's history."""


class ProxyHistoryQuery(ProxyUsageModel):
    """The page of a Proxy's history that a request asks for: its query string."""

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


class ProxyHistoryEntry(ProxyUsageModel):
    """One request that the Proxy forwarded, refused or could not forward."""

    id: int
    created_at: datetime = Field(..., description="When the request ended, in UTC.")
    user_profile_id: Optional[int] = Field(..., description="The caller's profile id, or null if it was deleted.")
    username: str
    key_id: Optional[str] = Field(..., description="The API key's public identifier, or null for none.")
    key_name: str
    method: str
    path: str = Field(..., description="The path, relative to the Proxy's base URL.")
    status: int = Field(..., description="The provider's HTTP status, or the Proxy's own error status.")
    model: str = Field(..., description="The model that answered, or empty.")
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost: float = Field(..., description="In USD.")
    elapsed_ms: int = Field(..., description="How long the request took, in milliseconds.")


class ProxyHistoryPage(ProxyUsageModel):
    """A page of a Proxy's history: its requests, newest first, as the user may see them."""

    proxy_id: int
    proxy_name: str
    scope: UsageScope
    entries: list[ProxyHistoryEntry]
    next_cursor: Optional[str] = Field(..., description="The before of the next page, or null after the last.")


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (ProxyUsageReport, ProxyHistoryPage)
"""The api's responses, whose schemas describe what the api sends.

Their dependencies are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (ProxyUsageQuery, ProxyHistoryQuery)
"""The api's requests."""


def contract_schema() -> SmarterDictType:
    """The contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model."""
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter Proxy usage api contract",
        description=(
            "The requests and responses of a Proxy's usage reports. Generated from "
            "smarter.apps.proxy.api.web.reports.usage_contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """The contract's JSON Schema, as the text of ``proxy-usage.schema.json``."""
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "HISTORY_PAGE_SIZE",
    "MAX_HISTORY_PAGE_SIZE",
    "NO_API_KEY",
    "ProxyHistoryEntry",
    "ProxyHistoryPage",
    "ProxyHistoryQuery",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "Granularity",
    "ProxyUsageAccount",
    "ProxyUsageApiKey",
    "ProxyUsageLlmModel",
    "ProxyUsageModel",
    "ProxyUsagePath",
    "ProxyUsagePeriod",
    "ProxyUsageQuery",
    "ProxyUsageReport",
    "ProxyUsageStatus",
    "ProxyUsageTotals",
    "ProxyUsageUser",
    "UsageScope",
    "contract_schema",
    "contract_schema_json",
]
