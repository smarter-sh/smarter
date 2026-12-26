"""
The JSON of the API key manager: what the web console and the platform send each other, as Pydantic models.

In the API key manager, a user sees their API keys, with what each one costs and when it was last used. They issue a key
for a new program, revoke the key of a stolen laptop, and attach a budget to a key that spends too much. A Proxy's API
Keys tab is the same manager, limited to the keys that may call only that Proxy.

The console is a separate program, written in TypeScript in a repository of its own. If the platform renamed a field,
the console would fail in the user's browser, not in a test. This module therefore defines each request and response
once. The views in :mod:`smarter.apps.core.drf.api.web.keys` validate every request with these models and build every
response from them, and the console's types are generated from the same definitions.

**What it provides**

- **Responses**: :class:`ApiKeyList`, the user's keys; :class:`ApiKeyItem`, one of them; and :class:`ApiKeyCreated`, a
  key that was just issued.
- **Requests**: :class:`ApiKeyCreateRequest` issues a key, and :class:`ApiKeyUpdateRequest` changes one.
- **The schema**: :func:`contract_schema` and :func:`contract_schema_json` return all of them as JSON Schema.

**How it works**

For example, a developer adds a field to :class:`ApiKeyItem`:

1. They run ``make api-keys-contract``, which runs ``manage.py export_api_keys_schema``. The command writes the new
   schema to ``api-keys.schema.json``, beside this module. A test fails if the committed file is out of date.
2. The web console generates its TypeScript types from the file, so its compiler finds each place that the change
   affects.

**Rules**

- The JSON is camelCase, and a request with a field that no model defines is refused.
- A key's secret token is in one response only, :class:`ApiKeyCreated`, which answers the request that issued the key.
  Smarter stores only a digest of the token, so it can't show it again.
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
"""The path of the contract's committed JSON Schema, from which the web console generates its TypeScript types."""
SCHEMA_ID = smarter_schema_id("api-keys.schema.json")

ApiKeyStatus = Literal["active", "revoked", "expired"]
"""
Whether an API key works.

- ``active``: the key authenticates.
- ``revoked``: the key was deactivated, and can be activated again.
- ``expired``: the key's expiry has passed, whether or not it was also deactivated.
"""


class ApiKeysModel(BaseModel):
    """
    The base class of every model in the API key manager's contract, which defines how they become JSON.

    Field names are snake_case in Python and camelCase in JSON, and either is accepted as input. A field that the model
    does not define is an error, so a misspelled field in a request is rejected instead of ignored. A response always
    contains every field, including those that have a default.
    """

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
        """Return the model as a dictionary of JSON values with camelCase keys."""
        return self.model_dump(mode="json")


class ApiKeyUsageDay(ApiKeysModel):
    """
    What one API key consumed on one day: its requests, its tokens and their cost.

    An ``ApiKeyUsage`` contains one for each day that it covers, from which the web console can draw a chart that shows,
    for example, that a program used far more tokens on Tuesday than on any other day. A day on which the key wasn't
    used is included, with zeros. ``cost`` is in USD.
    """

    day: date
    requests: int = Field(..., description="The requests that the key was charged for.")
    total_tokens: int
    cost: float = Field(..., description="The cost of the tokens, in USD.")


class ApiKeyUsage(ApiKeysModel):
    """
    What one API key consumed over the last weeks: the totals, and each day.

    It answers what a program costs, and whether anyone still uses it. Every ``ApiKeyItem`` contains one. The period
    ends today, and its length is the ``usageDays`` of the list.

    ``days`` has one entry for each day of the period, oldest first, and the other fields are the sums of those entries.
    ``cost`` is in USD. ``requests`` counts the charges to the key, so a request that costs nothing, such as ``smarter
    get``, isn't in it. The ``lastUsedAt`` of the ``ApiKeyItem`` includes those requests too.
    """

    requests: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost: float = Field(..., description="The cost of the tokens, in USD.")
    days: list[ApiKeyUsageDay]


class ApiKeyBudget(ApiKeysModel):
    """
    A budget that is attached to an API key, and what the key has spent against it so far.

    A budget protects the owner of a key from a program that spends too much, such as a script that calls an LLM in an
    endless loop. The same budget can be attached to many keys, and each key is then measured separately. An
    ``ApiKeyItem`` contains one ``ApiKeyBudget`` for each of the key's active budgets, measured when the response is
    built.

    **Fields**

    The limits and amounts are in the budget's ``unit``: USD for ``cost``, or a number of ``tokens``. A limit of 0 means
    that there is none.

    - ``periodicActual`` and ``periodicPercent``: the spending in the current period, which ends at ``periodEnd``. The
      percentage is null if there is no periodic limit.
    - ``absoluteActual``: the spending since the budget was attached to the key.
    - ``action``: ``block`` if reaching a limit stops the key's requests, or ``warn`` if it doesn't.
    - ``isLocked``: whether the budget blocks the key now. The key's ``status`` is still ``active``, and it works again
      when the limit no longer applies, for example in the next period.
    """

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
    """
    A budget that the user may attach to an API key, as the web console offers it.

    An ``ApiKeyList`` contains one for each budget that the user may read, by name. Only a superuser can create a
    budget, so a user may have none to choose from.

    The limits are in the budget's ``unit``: USD for ``cost``, or a number of ``tokens``. A limit of 0 means that there
    is none. ``id`` identifies the budget in the URL of the request that attaches it.
    """

    id: int
    name: str
    description: str
    unit: Literal["cost", "tokens"]
    period: Literal["hour", "day", "week", "month"]
    periodic_limit: float
    absolute_limit: float


class ApiKeyItem(ApiKeysModel):
    """
    An API key as the web console shows it: which program it is for, whether it works, and what it costs.

    An API key is a password that a program uses to call Smarter as the key's owner. The user should recognize each of
    their keys, and find those that nobody uses any more. The API returns one ``ApiKeyItem`` for each key in a list, and
    one for a key that a request issued or changed. It never contains the secret token.

    **Fields**

    - ``keyId``: identifies the key in URLs and reports. It isn't a secret.
    - ``prefix``: the first characters of the token, by which a person can recognize a key that they saved somewhere.
    - ``status``: ``active``; ``revoked``, if the key was deactivated; or ``expired``, which takes precedence over
      ``revoked``. Only an ``active`` key authenticates.
    - ``resourceScope``: the record locator of the one resource that the key may call, such as a Proxy's. If it is
      empty, the key may call the whole Smarter API with its owner's permissions.
    - ``allowedNetworks``: the networks from which the key may be used. If it is empty, the key may be used from
      anywhere.
    - ``lastUsedAt``: when the key was last used, to within a minute, or null if it never was.
    - ``canManage``: whether the user may revoke, delete and budget the key. It is true
      for every key that the API returns, because a user can't see the keys that they may not manage.
    """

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
    """
    The API keys that the user may see, and what the web console needs to manage them.

    It is the response to ``GET /api/web/authtoken/keys/``. ``objects`` contains the keys, newest first. The request can
    limit them to one key, or to those that may call only one resource.

    - ``budgets``: the budgets that the user may attach to a key.
    - ``usageDays``: the number of days that each key's ``usage`` covers, ending today.
    - ``canCreate``: whether the user may issue a key. It is false only if the request named a resource for which the
      user may not issue keys.
    """

    objects: list[ApiKeyItem]
    budgets: list[ApiKeyBudgetOption]
    usage_days: int = Field(..., description="The days that each key's usage covers, ending today.")
    can_create: bool = Field(..., description="Whether the user may issue a key here.")


class ApiKeyCreated(ApiKeysModel):
    """
    A new API key together with its secret token, which is shown only this once.

    It is the response, with the status ``201``, to the request that issued the key. ``token`` is what a program sends
    in its ``Authorization`` header. Smarter stores only a digest of it, so a user who loses the token must issue
    another key. ``apiKey`` describes the key as every later response does.
    """

    api_key: ApiKeyItem
    token: str = Field(..., description="The key's secret token. Smarter keeps only its digest.")


MAX_TAGS = 50
"""The maximum number of tags in the request to issue a key."""

MAX_TAG_LENGTH = 100
"""The maximum length of a tag, in characters."""

MAX_NETWORKS = 50
"""The maximum number of networks to which a request may limit a key."""

MAX_EXPIRY_DAYS = 3650
"""The longest time for which a key may be valid, in days, which is about ten years.

A key may also never expire.
"""


class ApiKeyCreateRequest(ApiKeysModel):
    """
    The request to issue an API key for a program.

    The key belongs to the user who sends the request.

    Only ``name`` is required. By default, the key never expires, and may call the whole Smarter API from anywhere. The
    other fields limit the harm that a leaked key can do. For example, the key of a company's website can be limited to
    one Proxy, to the addresses of the company's servers, and to a year.

    **Fields**

    - ``expiresInDays`` or ``expiresOn``: when the key expires, either after a number of days, or at the end of a date,
      UTC. A request may contain only one of them.
    - ``resourceScope``: the record locator of the one resource that the key may call. The user must be able to see the
      resource.
    - ``allowedNetworks``: the networks from which the key may be used. A single address is accepted, and becomes a
      network of one address.
    - ``tags`` and ``annotations``: for organizing keys, for example by team or client. Empty and repeated tags are
      removed.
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
        """
        Check that the request does not contain both ``expiresInDays`` and ``expiresOn``.

        :returns: The request, unchanged.
        :raises ValueError: If it contains both.
        """
        if self.expires_in_days is not None and self.expires_on is not None:
            raise ValueError("Give expiresInDays or expiresOn, not both.")
        return self

    @field_validator("allowed_networks")
    @classmethod
    def clean_allowed_networks(cls, v: list[str]) -> list[str]:
        """
        Check that each network is a CIDR range or an address, and convert it to its canonical form.

        :param v: The networks.
        :returns: The networks, such as ``203.0.113.0/24`` for ``203.0.113.7/24``.
        :raises ValueError: If one is neither a CIDR range nor an address.
        """
        networks = normalized_networks(v)
        return networks

    @model_validator(mode="after")
    def clean_tags(self) -> "ApiKeyCreateRequest":
        """
        Strip the whitespace around each tag, and remove empty and repeated tags.

        :returns: The request, with its tags changed.
        :raises ValueError: If a tag is longer than :data:`MAX_TAG_LENGTH`.
        """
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
    """
    The request to revoke an API key, to activate it again, or to change the networks from which it may be used.

    A request must contain at least one of the two fields, and a field that it omits is left unchanged.

    - ``isActive``: false revokes the key, so that the platform refuses its requests, and true activates it again. In an
      account for students, activating a key deletes the student's other keys in that account.
    - ``allowedNetworks``: replaces the entire list. An empty list allows the key to be used from anywhere.

    A key's name, expiry and scope cannot be changed with this request.
    """

    is_active: Optional[bool] = Field(None, description="False to revoke the key, true to activate it again.")
    allowed_networks: Optional[list[str]] = Field(
        None,
        max_length=MAX_NETWORKS,
        description="The networks, as CIDR ranges, that the key may be used from. Empty for anywhere.",
    )

    @field_validator("allowed_networks")
    @classmethod
    def clean_allowed_networks(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        """
        Check that each network is a CIDR range or an address, and convert it to its canonical form.

        :param v: The networks, or None if the request omits them.
        :returns: The networks in their canonical form, or None.
        :raises ValueError: If one is neither a CIDR range nor an address.
        """
        if v is None:
            return None
        networks = normalized_networks(v)
        return networks

    @model_validator(mode="after")
    def something_to_change(self) -> "ApiKeyUpdateRequest":
        """
        Check that the request changes something.

        :returns: The request, unchanged.
        :raises ValueError: If it contains neither ``isActive`` nor ``allowedNetworks``.
        """
        if self.is_active is None and self.allowed_networks is None:
            raise ValueError("Give isActive, allowedNetworks, or both.")
        return self


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (ApiKeyList, ApiKeyItem, ApiKeyCreated)
"""
The models of the responses, which the schema describes as the API sends them.

The models that they contain are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (ApiKeyCreateRequest, ApiKeyUpdateRequest)
"""The models of the request bodies, which the schema describes as the API accepts them."""


def contract_schema() -> SmarterDictType:
    """
    Return the JSON Schema (draft 2020-12) of the contract.

    :returns: The schema, with one definition in ``$defs`` for each model.
    """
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
    """
    Return the contract's JSON Schema as the text of ``api-keys.schema.json``.

    :returns: The schema as indented JSON with sorted keys, so that the file changes only when the contract does.
    """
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
