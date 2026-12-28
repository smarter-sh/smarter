"""
The contract of a Provider's usage reports: the JSON of their api, as Pydantic models.

A Provider's Reports tab in the web console reports every call that Smarter made to the Provider: an LLMClient's model
calls, the requests that a Proxy forwarded to it, and the guardrails' own LLM calls. It shows their tokens and cost per
day, week, month or year, for everyone that the user may see, one user, or one Smarter API key. For a superuser it also
compares them with what the provider itself billed, from the provider's own usage and cost api
(:attr:`ProviderUsageReport.billing`). Its api, :mod:`smarter.apps.backoffice.provider.api.web.reports.usage`, builds
every response from these models. The JSON is camelCase.

The Reports page's Model costs reports are in it too: every model of every Provider (:class:`ModelCostsReport`), and one
model (:class:`ModelCostDetailReport`), whose api is
:mod:`smarter.apps.backoffice.provider.api.web.reports.model_costs`.

``manage.py export_provider_usage_schema`` writes the models' JSON Schema to ``provider-usage.schema.json``, beside this
module, from which the web console generates its TypeScript types (``make provider-usage-contract``). A test fails if
the committed schema is out of date.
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

SCHEMA_PATH = Path(__file__).parent / "provider-usage.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("provider-usage.schema.json")
"""The ``$id`` of the contract's JSON Schema."""


CallSource = Literal["llmclient", "proxy", "guardrail"]
"""What called the Provider: an LLMClient's prompt, a Proxy's request, or a guardrail's own LLM call."""

BillingStatus = Literal["ok", "not_configured", "unsupported", "error"]
"""Whether the provider's own billing could be read.

``not_configured``: the Provider has no admin API key. ``unsupported``: Smarter can't read this provider's billing.
``error``: the provider refused or failed; the message says why.
"""


class ProviderUsageTotals(UsageReportModel):
    """The usage of a set of calls to the Provider."""

    requests: int = Field(default=0, description="The calls.")
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float = Field(default=0.0, description="The cost of the tokens, in USD, at Smarter's LLM prices.")
    unpriced_requests: int = Field(
        default=0, description="The calls whose model has no LLM price, and whose cost is therefore 0."
    )


class ProviderUsagePeriod(ProviderUsageTotals):
    """The usage of one day, week, month or year."""

    start: date = Field(..., description="The period's first day.")
    end: date = Field(..., description="The period's last day.")


class ProviderUsageUser(ProviderUsageTotals):
    """One user's usage over the report's range."""

    user_profile_id: Optional[int] = Field(
        ..., description="The user's profile id, or null if it was deleted, or the calls can't be attributed."
    )
    username: str = Field(
        ...,
        description=(
            "The user's username; empty if the user was deleted; '(not attributed)' for the calls that no user can "
            "be named for, e.g. calls that weren't journaled, so that the users add up to the report's totals."
        ),
    )


class ProviderUsageApiKey(ProviderUsageTotals):
    """One Smarter API key's usage over the report's range."""

    key_id: Optional[str] = Field(
        ..., description="The key's public identifier, or null for the calls that no key can be named for."
    )
    name: str = Field(
        ...,
        description=(
            "The key's name; '(not attributed)' for the calls that no key can be named for, those without a key and "
            "those that weren't journaled, so that the keys add up to the report's totals."
        ),
    )


class ProviderUsageAccount(ProviderUsageTotals):
    """One account's usage over the report's range."""

    account_id: Optional[int] = Field(
        ..., description="The account's id, or null for the calls that no account can be named for."
    )
    account_number: str = Field(..., description="The account's number, or empty for the unattributed calls.")
    name: str = Field(
        ...,
        description=(
            "The account's company name; '(not attributed)' for the calls that no account can be named for, those of "
            "deleted accounts and those that weren't journaled, so that the accounts add up to the report's totals."
        ),
    )


class ProviderUsageLlmModel(ProviderUsageTotals):
    """One LLM model's usage over the report's range."""

    model: str = Field(
        ...,
        description=(
            "The model that answered, or empty if the provider named none; '(not attributed)' for the calls that no "
            "model can be named for, so that the models add up to the report's totals."
        ),
    )


class ProviderUsageSource(ProviderUsageTotals):
    """The usage of one LLMClient, Proxy or Guardrail over the report's range: the calls that it made."""

    source: Optional[CallSource] = Field(
        ..., description="The kind of the source, or null for the calls that no source can be named for."
    )
    name: str = Field(
        ...,
        description=(
            "The LLMClient's, Proxy's or Guardrail's name, or empty if it was deleted; '(not attributed)' for the "
            "calls that no source can be named for, e.g. those that weren't journaled, so that the sources add up to "
            "the report's totals."
        ),
    )


class ProviderBilledDay(UsageReportModel):
    """What the provider billed for one day, in UTC."""

    day: date
    cost: float = Field(..., description="In USD.")


class ProviderBilledLineItem(UsageReportModel):
    """What the provider billed for one line of its invoice over the range, e.g. a model's input tokens."""

    name: str = Field(..., description="The provider's name for the line, e.g. 'gpt-6-luna, input'.")
    cost: float = Field(..., description="In USD.")


class ProviderBilledProject(UsageReportModel):
    """What the provider billed to one of its projects (OpenAI) or workspaces (Anthropic) over the range."""

    project_id: str = Field(..., description="The provider's id of the project or workspace, or empty for the default.")
    cost: float = Field(..., description="In USD.")


class ProviderBilledApiKey(UsageReportModel):
    """
    One of the provider's own API keys, and its usage over the range, from the provider's usage api.

    Every key of the provider's organization is listed, not only Smarter's, so that usage from outside Smarter, e.g.
    a developer's key, can be found.
    """

    key_id: str = Field(..., description="The provider's id of the key, or empty for usage without one.")
    name: str = Field(..., description="The key's name at the provider, or empty if it could not be read.")
    hint: str = Field(..., description="The provider's redacted form of the key, e.g. 'sk-abc...wxyz', or empty.")
    project_id: str = Field(..., description="The key's project or workspace, or empty.")
    requests: int = Field(..., description="The model requests that the provider counted, or 0 if it counts none.")
    input_tokens: int
    output_tokens: int
    is_platform_key: bool = Field(
        ...,
        description="Whether it is the key that this Smarter platform sends with its requests (production_api_key).",
    )


class ProviderBilling(UsageReportModel):
    """
    What the provider itself billed over the report's range, and how it compares with what Smarter recorded.

    ``billedCost`` is the provider's whole organization: every key, every project, Smarter's and others'.
    ``recordedCost`` is every call that Smarter recorded to this Provider, for every account, whatever the report's
    filters. ``unrecordedCost``, their difference, is what was billed for usage that didn't go through this platform
    (or that Smarter couldn't price). A provider reports its costs some hours late, so the last day may be incomplete.
    """

    status: BillingStatus
    message: str = Field(..., description="Why the billing could not be read, or empty.")
    vendor: str = Field(..., description="Whose billing api was read, e.g. 'openai', or empty.")
    fetched_at: Optional[datetime] = Field(..., description="When the provider's api was read, or null.")
    billed_cost: float = Field(default=0.0, description="In USD.")
    recorded_cost: float = Field(default=0.0, description="In USD.")
    unrecorded_cost: float = Field(default=0.0, description="billedCost minus recordedCost, in USD.")
    days: list[ProviderBilledDay] = Field(default_factory=list, description="Oldest first.")
    line_items: list[ProviderBilledLineItem] = Field(default_factory=list, description="Costliest first.")
    projects: list[ProviderBilledProject] = Field(default_factory=list, description="Costliest first.")
    api_keys: list[ProviderBilledApiKey] = Field(default_factory=list, description="The most tokens first.")


class ProviderUsageQuery(UsageReportModel):
    """The report that a request asks for: its query string."""

    granularity: Granularity = "day"
    start: Optional[date] = Field(default=None, description="The range's first day. By default, from the granularity.")
    end: Optional[date] = Field(default=None, description="The range's last day. By default, today.")
    user: Optional[int] = Field(default=None, description="Only the calls of the user with this profile id.")
    api_key: Optional[str] = Field(
        default=None,
        description=f"Only the calls of the API key with this key id, or '{NO_API_KEY}' for those without one.",
    )


class ProviderUsageReport(UsageReportModel):
    """
    A Provider's usage report: its totals, one row per period, oldest first, and the usage of each user, API key,.

    account, model and source, and, for a superuser, the provider's own billing.

    A superuser's unfiltered totals and periods count every call that Smarter charged to the Provider, journaled or
    not. Every breakdown, and every other report, counts the journaled calls only, whose charges name their user,
    account, key and source, for as long as the journal keeps them.

    periods, totals, accounts, models and sources are filtered by both user and apiKey. users is filtered by apiKey
    only, and apiKeys by user only, so that each lists every choice that the other filter leaves. Each breakdown is
    costliest first. billing is null unless the user is a superuser.
    """

    provider_id: int
    provider_name: str
    granularity: Granularity
    start: date
    end: date
    user: Optional[int]
    api_key: Optional[str]
    scope: UsageScope
    totals: ProviderUsageTotals
    periods: list[ProviderUsagePeriod]
    users: list[ProviderUsageUser]
    api_keys: list[ProviderUsageApiKey]
    accounts: list[ProviderUsageAccount]
    models: list[ProviderUsageLlmModel]
    sources: list[ProviderUsageSource]
    billing: Optional[ProviderBilling]


###############################################################################
# Model costs: every Provider's models
###############################################################################
ModelPriceSource = Literal["catalog", "llm", "human"]
"""Who set a model's price: a person (``human``).

``catalog`` and ``llm`` name the retired price catalog and LLM Price Checker.
"""


class ModelCostsQuery(UsageReportModel):
    """The Model costs report that a request asks for: its query string."""

    granularity: Granularity = "day"
    start: Optional[date] = Field(default=None, description="The range's first day. By default, from the granularity.")
    end: Optional[date] = Field(default=None, description="The range's last day. By default, today.")


class ModelCostDetailQuery(ModelCostsQuery):
    """One model's report that a request asks for: its query string."""

    provider: int = Field(..., description="The Provider's id.")
    model: str = Field(..., min_length=1, max_length=255, description="The model's name, as its calls were charged.")


class ModelCostRow(ProviderUsageTotals):
    """One model of one Provider, and its usage over the report's range."""

    provider_id: Optional[int] = Field(
        ..., description="The Provider's id, or null if it was deleted, or for the unattributed calls."
    )
    provider_name: str = Field(..., description="The Provider's name, or empty if providerId is null.")
    model: str = Field(
        ...,
        description=(
            "The model's name, as its calls were charged, or empty if none was recorded; '(not attributed)' for the "
            "calls that no model can be named for, so that the rows add up to the report's totals."
        ),
    )
    cost_per_million: Optional[float] = Field(
        ..., description="The cost of a million of its priced tokens, on average, in USD, or null if none was priced."
    )
    is_priced: bool = Field(..., description="Whether the model has a price now, for its next call.")
    last_called_at: Optional[datetime] = Field(..., description="Its latest call of the range, or null.")


class ModelCostsReport(UsageReportModel):
    """
    What each model of every Provider cost over a range, the costliest first, with the range's periods and totals.

    As a Provider's report, a superuser's counts every call that Smarter ever charged; anyone else's, the journaled
    calls that they may see. The calls that no model can be named for are one '(not attributed)' row.
    """

    scope: UsageScope
    granularity: Granularity
    start: date
    end: date
    totals: ProviderUsageTotals
    periods: list[ProviderUsagePeriod]
    models: list[ModelCostRow]
    prices_url: Optional[str] = Field(..., description="Where a superuser sets the LLM prices, or null for others.")


class ModelPrice(UsageReportModel):
    """A model's price now, in USD per million tokens."""

    model: str = Field(..., description="The model that it is the price of: a dated release may have its base model's.")
    price: float = Field(..., description="The blended price, for calls whose tokens aren't split.")
    input_price: Optional[float] = Field(..., description="The price of prompt tokens, or null if it has only one.")
    output_price: Optional[float] = Field(
        ..., description="The price of completion tokens, or null if it has only one."
    )
    source: ModelPriceSource
    source_url: str = Field(..., description="The provider's page that publishes the price, or empty.")
    checked_at: Optional[datetime] = Field(..., description="When it was last checked against its page, or null.")


class ModelCostDetailReport(UsageReportModel):
    """
    One model's usage over a range: its price, its totals and periods, and who used it, each the costliest first.

    It counts the calls whose charges are kept, for as long as their journal entries are.
    """

    scope: UsageScope
    provider_id: int
    provider_name: str
    model: str
    granularity: Granularity
    start: date
    end: date
    price: Optional[ModelPrice] = Field(..., description="Its price now, or null if it has none.")
    prices_url: Optional[str] = Field(..., description="Where a superuser sets the LLM prices, or null for others.")
    totals: ProviderUsageTotals
    periods: list[ProviderUsagePeriod]
    accounts: list[ProviderUsageAccount]
    users: list[ProviderUsageUser]
    sources: list[ProviderUsageSource]


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (ProviderUsageReport, ModelCostsReport, ModelCostDetailReport)
"""The api's responses, whose schemas describe what the api sends.

Their dependencies are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (ProviderUsageQuery, ModelCostsQuery, ModelCostDetailQuery)
"""The api's requests."""


def contract_schema() -> SmarterDictType:
    """
    Return the contract's JSON Schema (draft 2020-12), with one definition, in ``$defs``, per model.

    :returns: The schema of the api's requests and responses.
    """
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter Provider usage api contract",
        description=(
            "The requests and responses of a Provider's usage reports, and of the Model costs reports. Generated from "
            "smarter.apps.backoffice.provider.api.web.reports.usage_contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the contract's JSON Schema as the text of the committed file, ``provider-usage.schema.json``.

    :returns: The schema, indented, with its keys sorted, so that a change of the contract is a small difference in the
        file.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "NO_API_KEY",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "BillingStatus",
    "CallSource",
    "ModelCostDetailQuery",
    "ModelCostDetailReport",
    "ModelCostRow",
    "ModelCostsQuery",
    "ModelCostsReport",
    "ModelPrice",
    "ModelPriceSource",
    "ProviderBilledApiKey",
    "ProviderBilledDay",
    "ProviderBilledLineItem",
    "ProviderBilledProject",
    "ProviderBilling",
    "ProviderUsageAccount",
    "ProviderUsageApiKey",
    "ProviderUsageLlmModel",
    "ProviderUsagePeriod",
    "ProviderUsageQuery",
    "ProviderUsageReport",
    "ProviderUsageSource",
    "ProviderUsageTotals",
    "ProviderUsageUser",
    "contract_schema",
    "contract_schema_json",
]
