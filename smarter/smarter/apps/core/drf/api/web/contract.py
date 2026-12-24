"""
The contract of the web console's API key manager: the JSON of its api, as Pydantic models.

The API key manager lists a user's Smarter API keys with their usage and budgets, issues keys,
revokes and deletes them, and attaches budgets to them and detaches them. A Proxy's API Keys tab
shows it for the keys scoped to the Proxy. Its api, :mod:`smarter.apps.core.drf.api.web.keys`, builds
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

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel
from pydantic.json_schema import models_json_schema

from smarter.common.utils.networks import normalized_networks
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
    allowed_networks: list[str] = Field(
        ..., description="The networks, as CIDR ranges, that the key may be used from, or empty for anywhere."
    )
    owner: str = Field(..., description="The username of the key's owner.")
    tags: list[str] = Field(..., description="The key's tags, e.g. to group the keys of one team or client.")
    annotations: dict[str, str] = Field(
        ..., description="The key's annotations: string keys and values, as in a manifest's metadata."
    )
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


MAX_TAGS = 50
"""The most tags that a key may have."""

MAX_TAG_LENGTH = 100
"""The longest tag."""

MAX_NETWORKS = 50
"""The most networks that a key may be used from."""

MAX_EXPIRY_DAYS = 3650
"""The furthest in the future that a key may expire, in days."""


class ApiKeyCreateRequest(ApiKeysModel):
    """
    The request to issue a key.

    A key expires after ``expiresInDays``, or at the end of the day ``expiresOn``, or never: a request
    gives one of them at most.
    """

    name: str = Field(..., min_length=1, max_length=255)
    description: str = ""
    expires_in_days: Optional[int] = Field(
        None, ge=1, le=MAX_EXPIRY_DAYS, description="Days until the key expires, or null."
    )
    expires_on: Optional[date] = Field(
        None, description="The last day on which the key works: it expires at the end of it, UTC. Or null."
    )
    resource_scope: str = Field("", description="The record locator of the one resource that the key may call.")
    allowed_networks: list[str] = Field(
        default_factory=list,
        max_length=MAX_NETWORKS,
        description="The networks, as CIDR ranges such as 203.0.113.0/24, that the key may be used from. Empty for anywhere.",
    )
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS, description="The key's tags.")
    annotations: dict[str, str] = Field(
        default_factory=dict, description='The key\'s annotations, e.g. {"acme.com/team": "data"}.'
    )

    @model_validator(mode="after")
    def one_expiry(self) -> "ApiKeyCreateRequest":
        """Refuse a request that gives both expiresInDays and expiresOn."""
        if self.expires_in_days is not None and self.expires_on is not None:
            raise ValueError("Give expiresInDays or expiresOn, not both.")
        return self

    @field_validator("allowed_networks")
    @classmethod
    def clean_allowed_networks(cls, v: list[str]) -> list[str]:
        """Refuse a network that isn't a CIDR range or an address, and write each in its canonical form."""
        networks = normalized_networks(v)
        return networks

    @model_validator(mode="after")
    def clean_tags(self) -> "ApiKeyCreateRequest":
        """Strip the tags, drop empty and repeated ones, and refuse one that is too long."""
        cleaned: list[str] = []
        for tag in self.tags:
            stripped = tag.strip()
            if not stripped:
                continue
            if len(stripped) > MAX_TAG_LENGTH:
                raise ValueError(f"A tag may have at most {MAX_TAG_LENGTH} characters.")
            if stripped not in cleaned:
                cleaned.append(stripped)
        self.tags = cleaned
        return self


class ApiKeyUpdateRequest(ApiKeysModel):
    """The request to revoke a key, or to activate it again, or to change the networks it may be used from."""

    is_active: Optional[bool] = Field(None, description="False to revoke the key, true to activate it again.")
    allowed_networks: Optional[list[str]] = Field(
        None,
        max_length=MAX_NETWORKS,
        description="The networks, as CIDR ranges, that the key may be used from. Empty for anywhere.",
    )

    @field_validator("allowed_networks")
    @classmethod
    def clean_allowed_networks(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        """Refuse a network that isn't a CIDR range or an address, and write each in its canonical form."""
        if v is None:
            return None
        networks = normalized_networks(v)
        return networks

    @model_validator(mode="after")
    def something_to_change(self) -> "ApiKeyUpdateRequest":
        """Refuse a request that changes nothing."""
        if self.is_active is None and self.allowed_networks is None:
            raise ValueError("Give isActive, allowedNetworks, or both.")
        return self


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
            "smarter.apps.core.drf.api.web.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """The contract's JSON Schema, as the text of ``api-keys.schema.json``."""
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "MAX_EXPIRY_DAYS",
    "MAX_TAGS",
    "MAX_TAG_LENGTH",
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
