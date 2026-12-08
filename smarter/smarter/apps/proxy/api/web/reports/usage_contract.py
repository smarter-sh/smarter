"""
The contract of a Proxy's usage reports: the JSON of their api, as Pydantic models.

A Proxy's Usage tab in the web console reports the requests that the Proxy forwarded, their tokens and their cost,
per day, week, month or year, for everyone that the user may see, one user, or one Smarter API key. Its api,
:mod:`smarter.apps.proxy.api.web.reports.usage`, builds every response from these models. The JSON is camelCase.

``manage.py export_proxy_usage_schema`` writes the models' JSON Schema to ``proxy-usage.schema.json``, beside
this module, from which the web console generates its TypeScript types (``make proxy-usage-contract``). A test
fails if the committed schema is out of date.
"""

from datetime import date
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
    A Proxy's usage report: its totals, one row per period, oldest first, and the usage of each user and each API key.

    periods and totals are filtered by both user and apiKey. users is filtered by apiKey only, and apiKeys by user
    only, so that each lists every choice that the other filter leaves.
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


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (ProxyUsageReport,)
"""The api's responses, whose schemas describe what the api sends.

Their dependencies are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (ProxyUsageQuery,)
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
    "NO_API_KEY",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "Granularity",
    "ProxyUsageApiKey",
    "ProxyUsageModel",
    "ProxyUsagePeriod",
    "ProxyUsageQuery",
    "ProxyUsageReport",
    "ProxyUsageTotals",
    "ProxyUsageUser",
    "UsageScope",
    "contract_schema",
    "contract_schema_json",
]
