"""
The contract of the web console's API key manager: the JSON of its api, as Pydantic models.

The API key manager lists a user's Smarter API keys with their usage and budgets, issues keys,
revokes and deletes them, and attaches budgets to them and detaches them. A Proxy's API Keys tab
shows it for the keys scoped to the Proxy. Its api, :mod:`smarter.lib.drf.api.web.keys`, builds
every response from these models. The JSON is camelCase.

``manage.py export_api_keys_schema`` writes the models' JSON Schema to ``api-keys.schema.json``,
beside this module, from which the web console generates its TypeScript types (``make
api-keys-contract``). A test fails if the committed schema is out of date.

A key's secret token is in one response only, :class:`ApiKeyCreated`, which answers the request
that issued it. Smarter keeps only its digest, so it can never show it again.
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

SCHEMA_PATH = Path(__file__).parent / "api-keys.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("api-keys.schema.json")

ApiKeyStatus = Literal["active", "revoked", "expired"]
"""A key's status: it authenticates, it was revoked (deactivated), or its expiry has passed."""


class ApiKeysModel(BaseModel):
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


class ApiKeyUsageDay(ApiKeysModel):
    """A key's usage on one day."""

    day: date
    requests: int = Field(..., description="The requests that the key was charged for.")
    total_tokens: int
    cost: float = Field(..., description="The cost of the tokens, in USD.")


class ApiKeyUsage(ApiKeysModel):
    """A key's usage over the manager's window of days, with one entry per day, oldest first."""

    requests: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost: float = Field(..., description="The cost of the tokens, in USD.")
    days: list[ApiKeyUsageDay]


class ApiKeyBudget(ApiKeysModel):
    """A budget attached to a key, with the key's spending against it now."""

    id: int
    name: str
    unit: Literal["cost", "tokens"] = Field(..., description="What the limits measure: cost in USD, or total tokens.")
    period: Literal["hour", "day", "week", "month"]
    action: Literal["block", "warn"]
    periodic_limit: float = Field(..., description="The most that may be spent in a period. 0 means no limit.")
    periodic_actual: float = Field(..., description="What the key has spent in the current period.")
    periodic_percent: Optional[float] = Field(None, description="periodicActual as a percentage of its limit.")
    absolute_limit: float = Field(..., description="The most that may be spent in total. 0 means no limit.")
    absolute_actual: float = Field(..., description="What the key has spent since the budget was attached.")
    period_end: datetime = Field(..., description="When the current period ends.")
    is_locked: bool = Field(..., description="Whether the budget blocks the key's requests now.")


class ApiKeyBudgetOption(ApiKeysModel):
    """A budget that the user may attach to a key."""

    id: int
    name: str
    description: str
    unit: Literal["cost", "tokens"]
    period: Literal["hour", "day", "week", "month"]
    periodic_limit: float
    absolute_limit: float


class ApiKeyItem(ApiKeysModel):
    """A Smarter API key, without its secret token."""

    key_id: str = Field(..., description="The key's public identifier.")
    name: str
    description: str
    prefix: str = Field(..., description="The first characters of the token, to recognize the key by.")
    status: ApiKeyStatus
    resource_scope: str = Field(
        ..., description="The record locator of the one resource that the key may call, or empty for the whole api."
    )
    owner: str = Field(..., description="The username of the key's owner.")
    created_at: Optional[datetime]
    expires_at: Optional[datetime] = Field(None, description="When the key expires, or null for never.")
    last_used_at: Optional[datetime] = Field(None, description="When the key was last used, to within a minute.")
    can_manage: bool = Field(..., description="Whether the user may revoke, delete and budget the key.")
    usage: ApiKeyUsage
    budgets: list[ApiKeyBudget]


class ApiKeyList(ApiKeysModel):
    """The manager's keys, and the budgets that the user may attach to them."""

    objects: list[ApiKeyItem]
    budgets: list[ApiKeyBudgetOption]
    usage_days: int = Field(..., description="The days that each key's usage covers, ending today.")
    can_create: bool = Field(..., description="Whether the user may issue a key here.")


class ApiKeyCreated(ApiKeysModel):
    """A key that was just issued, with its secret token, which is never shown again."""

    api_key: ApiKeyItem
    token: str = Field(..., description="The key's secret token. Smarter keeps only its digest.")


class ApiKeyCreateRequest(ApiKeysModel):
    """The request to issue a key."""

    name: str = Field(..., min_length=1, max_length=255)
    description: str = ""
    expires_in_days: Optional[int] = Field(None, ge=1, le=3650, description="Days until the key expires, or null.")
    resource_scope: str = Field("", description="The record locator of the one resource that the key may call.")


class ApiKeyUpdateRequest(ApiKeysModel):
    """The request to revoke a key, or to activate it again."""

    is_active: bool


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (ApiKeyList, ApiKeyItem, ApiKeyCreated)
"""The api's responses, whose schemas describe what the api sends.

Their dependencies are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (ApiKeyCreateRequest, ApiKeyUpdateRequest)
"""The api's request bodies."""


def contract_schema() -> SmarterDictType:
    """The contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model."""
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter API key manager api contract",
        description=(
            "The requests and responses of the web console's API key manager. Generated from "
            "smarter.lib.drf.api.web.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """The contract's JSON Schema, as the text of ``api-keys.schema.json``."""
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "ApiKeyBudget",
    "ApiKeyBudgetOption",
    "ApiKeyCreateRequest",
    "ApiKeyCreated",
    "ApiKeyItem",
    "ApiKeyList",
    "ApiKeyStatus",
    "ApiKeyUpdateRequest",
    "ApiKeyUsage",
    "ApiKeyUsageDay",
    "ApiKeysModel",
    "contract_schema",
    "contract_schema_json",
]
