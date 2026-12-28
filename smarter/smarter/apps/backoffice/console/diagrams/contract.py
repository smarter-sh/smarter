"""
The contract of the web console's diagrams of a resource: their JSON, as Pydantic models.

See :mod:`smarter.apps.backoffice.console.diagrams`. The JSON is camelCase. The console's ``@smarter/common`` package draws the
diagrams, and generates its TypeScript types from ``resource-diagrams.schema.json``, beside this module, which
``manage.py export_resource_diagrams_schema`` writes (``make resource-diagrams-contract``). A test fails if the
committed schema is out of date.

The JSON has no sentences: the console writes them, in the user's language. A resource that the user may not read is in
a diagram, because it takes part in what happens, but it isn't named.
"""

from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from pydantic.json_schema import models_json_schema

from smarter.apps.backoffice.console.dependency_tree import SAMDependencyTreeNode
from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "resource-diagrams.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("resource-diagrams.schema.json")
"""The ``$id`` of the committed JSON Schema."""

MAX_TRIED_TEXT = 4000
"""The most characters of a text that the user tries."""

GuardrailActionValue = Literal["log", "flag", "redact", "transform", "block", "escalate"]
"""A test checks that these are the values of :class:`smarter.apps.backoffice.guardrail.models.GuardrailAction`."""

GuardrailOutcomeValue = Literal[
    "passed",
    "logged",
    "flagged",
    "redacted",
    "transformed",
    "escalated",
    "blocked",
    "monitored",
    "failed",
    "failed_blocked",
]
"""What a guardrail did to a text: nothing, its action, only a record, or it failed, and perhaps blocked because of it."""

BudgetedRole = Literal["provider", "llmclient", "proxy", "user", "account", "api_key", "tool"]
"""What a resource is to a prompt whose budgets are checked."""


class DiagramModel(BaseModel):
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
        """
        Return the model as the view sends it.

        :returns: The fields that JSON can hold, with camelCase names.
        """
        return self.model_dump(mode="json")


###############################################################################
# What happens to a prompt
###############################################################################
class PromptCheck(DiagramModel):
    """A guardrail, where it checks a prompt.

    One that the user may not read has only its place among the others.
    """

    name: Optional[str] = Field(default=None, description="The guardrail's name, or null if the user may not read it.")
    description: str = Field(default="", description="The guardrail's description.")
    url: Optional[str] = Field(default=None, description="Its manifest page in the web console.")
    priority: Optional[int] = Field(default=None, description="Its priority. The lowest runs first.")
    action: Optional[GuardrailActionValue] = Field(default=None, description="What it does when it triggers.")
    is_monitor: bool = Field(default=False, description="Whether it only records what it would have done.")
    blocks_on_failure: bool = Field(default=False, description="Whether the prompt is blocked if the check fails.")
    calls_model: bool = Field(default=False, description="Whether the check calls a Provider, which costs tokens.")
    is_both: bool = Field(default=False, description="Whether it checks both the message and the reply.")
    message: Optional[str] = Field(default=None, description="What the user is told when it blocks, if it can block.")


class PromptModel(DiagramModel):
    """The model that answers a prompt, and what it can use to do so."""

    provider: Optional[str] = Field(default=None, description="The Provider's name, or null if it can't be named.")
    model: Optional[str] = Field(default=None, description="The model, or null when the caller of a Proxy names it.")
    tools: list[str] = Field(default_factory=list, description="The plugins, MCPClients and so on that it can use.")
    hidden_tools: int = Field(default=0, description="How many more it can use that the user may not read.")


class PromptPath(DiagramModel):
    """What happens to a prompt that is sent to an LLMClient, or through a Proxy."""

    kind: Literal["LLMClient", "Proxy"]
    name: str
    is_on: bool = Field(..., description="Whether it takes prompts. An inactive Proxy refuses every one.")
    input: list[PromptCheck] = Field(..., description="The guardrails that check the message, in their order.")
    model: PromptModel
    output: list[PromptCheck] = Field(..., description="The guardrails that check the reply, in their order.")
    off: list[str] = Field(..., description="The names of its guardrails that are turned off, so they check nothing.")


class TriedText(DiagramModel):
    """A text that the user tries: a message, or a reply."""

    stage: Literal["input", "output"] = Field(..., description="Whether it is a message, or the model's reply.")
    text: str = Field(..., min_length=1, max_length=MAX_TRIED_TEXT)


class TriedCheck(DiagramModel):
    """What a guardrail did to the text."""

    name: Optional[str] = Field(default=None, description="The guardrail's name, or null if the user may not read it.")
    outcome: GuardrailOutcomeValue
    text: Optional[str] = Field(default=None, description="The text after it, if the guardrail changed it.")
    reason: Optional[str] = Field(default=None, description="Why it triggered, in its own words, if it says.")


class TryResult(DiagramModel):
    """What the guardrails of one stage did to a text.

    The ones after a guardrail that blocked didn't run.
    """

    stage: Literal["input", "output"]
    checks: list[TriedCheck]
    is_blocked: bool
    text: str = Field(
        ..., description="What goes on: the text as the guardrails left it, or if one blocked, its message."
    )


###############################################################################
# Which budget stops a prompt first
###############################################################################
class BudgetGauge(DiagramModel):
    """A limit of a budget, and how much of it is used."""

    budget: str = Field(..., description="The budget's name.")
    unit: Literal["cost", "tokens"]
    period: Optional[Literal["hour", "day", "week", "month"]] = Field(
        default=None, description="The billing period of the limit, or null for a limit on the total."
    )
    limit: float
    actual: float
    percent: float
    warning_percent: int = Field(..., description="The percentage at which a warning is sent, or 0 for never.")
    is_warn_only: bool = Field(..., description="Whether reaching the limit only sends a signal, and stops nobody.")
    renews_at: Optional[datetime] = Field(default=None, description="When the billing period ends.")
    stops_at: Optional[datetime] = Field(
        default=None,
        description="When it will stop prompts, if spending goes on as it did. Null if it won't, or it is too early.",
    )
    message: Optional[str] = Field(default=None, description="What the budget tells people when it stops them.")


class BudgetCheck(DiagramModel):
    """A resource whose budgets a prompt must respect."""

    role: BudgetedRole
    name: Optional[str] = Field(default=None, description="Its name, or null if it can't be named.")
    is_hidden: bool = Field(default=False, description="Whether the user may not see if it has budgets.")
    stopped_message: Optional[str] = Field(
        default=None, description="What a prompt is told now, if a budget of it stops prompts, or null."
    )
    gauges: list[BudgetGauge] = Field(default_factory=list)


class BudgetRef(DiagramModel):
    """A gauge of the diagram, or a check whose gauges the user may not see."""

    check: int = Field(..., description="The index of the check.")
    gauge: Optional[int] = Field(default=None, description="The index of its gauge.")


class BudgetChecks(DiagramModel):
    """The budgets that a prompt must respect, and which one stops it first."""

    kind: Literal["LLMClient", "Proxy"]
    name: str
    payer: Literal["you", "owner"] = Field(..., description="Who pays for the prompts that the diagram is of.")
    has_other_payer: bool = Field(..., description="Whether someone else pays for other prompts, e.g. the owner.")
    checks: list[BudgetCheck] = Field(..., description="What a prompt is checked against, in order.")
    tools: list[BudgetCheck] = Field(
        ..., description="The tools that have a budget, which stops the tool, but not the prompt."
    )
    is_stopped: bool = Field(..., description="Whether a budget stops prompts now.")
    first: Optional[BudgetRef] = Field(
        default=None, description="What stops prompts, or will first at the pace of now, or null if nothing will."
    )


###############################################################################
# What a change reaches
###############################################################################
class ReachedResource(DiagramModel):
    """A resource that a change reaches.

    ``node`` is the resource. It has no description of its own, which would make the TypeScript generator copy the
    node's type.
    """

    node: SAMDependencyTreeNode
    account: Optional[str] = Field(default=None, description="Its account's name, if the user may open the account.")
    is_other_account: bool = Field(default=False, description="Whether it is in another account than the one changed.")
    is_live: Optional[bool] = Field(
        default=None, description="Whether people can use it now: a deployed LLMClient, or an active Proxy."
    )
    used_through: list[str] = Field(
        default_factory=list, description="The record locators of what it uses on the way to the resource changed."
    )


class ReachLevel(DiagramModel):
    """The resources that are the same number of steps from the one that is changed."""

    resources: list[ReachedResource]
    more: int = Field(default=0, description="How many more there are that the diagram doesn't draw.")


class ChangeReach(DiagramModel):
    """Everything that uses a resource, directly or not."""

    kind: str
    name: str
    is_live: Optional[bool] = Field(default=None, description="Whether people can use the resource itself now.")
    levels: list[ReachLevel] = Field(..., description="The first has the resources that use it directly.")
    total: int = Field(..., description="How many resources a change reaches.")
    accounts: int = Field(..., description="How many accounts they are in.")
    live: int = Field(..., description="How many of them people can use now.")
    is_partial: bool = Field(default=False, description="Whether there are more than were looked for.")


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (PromptPath, TryResult, BudgetChecks, ChangeReach)
"""What the views send."""
REQUEST_MODELS: tuple[type[BaseModel], ...] = (TriedText,)
"""What the console sends."""


def contract_schema() -> SmarterDictType:
    """
    Return the contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model.

    :returns: The schema.
    """
    models = [(model, "serialization") for model in RESPONSE_MODELS + REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter resource diagrams contract",
        description=(
            "The web console's diagrams of what a resource's settings result in: what happens to a prompt, which "
            "budget stops it first, and what a change reaches. Generated from "
            "smarter.apps.backoffice.console.diagrams.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the contract's JSON Schema, as the text of ``resource-diagrams.schema.json``.

    :returns: The schema, as indented JSON with sorted keys and a final newline.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "BudgetCheck",
    "BudgetChecks",
    "BudgetGauge",
    "BudgetRef",
    "BudgetedRole",
    "ChangeReach",
    "DiagramModel",
    "GuardrailActionValue",
    "GuardrailOutcomeValue",
    "MAX_TRIED_TEXT",
    "PromptCheck",
    "PromptModel",
    "PromptPath",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "ReachLevel",
    "ReachedResource",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "TriedCheck",
    "TriedText",
    "TryResult",
    "contract_schema",
    "contract_schema_json",
]
