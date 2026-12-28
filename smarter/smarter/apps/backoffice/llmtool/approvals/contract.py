"""
The contract of the web console's Approvals page: the JSON of its api, as Pydantic models.

The Approvals page lists the requests for approval of a tool call that the signed-in user may decide, and lets them
allow or deny each one that waits. Its api, :mod:`smarter.apps.backoffice.llmtool.api.web.approvals`, builds every
response from these models, and reads every request body with them. The JSON is camelCase.

``manage.py export_tool_call_approvals_schema`` writes the models' JSON Schema to ``tool-call-approvals.schema.json``,
beside this module, from which the console generates its TypeScript types (``make tool-call-approvals-contract``). A
test fails if the committed schema is out of date.

An approver sees what they decide: the tool, its resource, the exact arguments that will run, the LLMClient, and the
signed-in user who was chatting. The chat's signed-in end user stays encrypted, and is never shown.
"""

from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from pydantic.alias_generators import to_camel
from pydantic.json_schema import models_json_schema

from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "tool-call-approvals.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("tool-call-approvals.schema.json")
"""The ``$id`` of the committed JSON Schema."""

MAXIMUM_REASON_LENGTH = 1000
"""The longest note that an approver may give with a decision, which the LLM is told."""

ToolCallApprovalStatus = Literal["pending", "approved", "denied", "expired", "failed"]
"""The status of a request: :class:`ToolCallApproval.Status`'s values."""


class ToolCallApprovalsModel(BaseModel):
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
        Return the model as the api returns it.

        :returns: The model's fields, as JSON.
        """
        return self.model_dump(mode="json")


class ToolCallApprovalItem(ToolCallApprovalsModel):
    """A request for approval of a tool call, as the Approvals page shows it."""

    id: int
    llmclient: str = Field(..., description="The name of the LLMClient whose chat called the tool.")
    tool: str = Field(..., description="The tool's name, as people know it.")
    resource: str = Field(..., description="The name of the resource that offers the tool, or empty.")
    arguments: JsonValue = Field(..., description="The exact arguments that run if the call is allowed.")
    requested_by: Optional[str] = Field(
        None, description="The username of the signed-in user who was chatting, or null for a visitor."
    )
    status: ToolCallApprovalStatus
    created_at: datetime
    expires_at: datetime
    decided_by: Optional[str] = Field(None, description="The username of whoever decided, or null.")
    decided_at: Optional[datetime] = None
    reason: str = Field(..., description="The approver's note, or why the request ended, e.g. expired.")
    can_decide: bool = Field(..., description="Whether the signed-in user may allow or deny it now.")

    @classmethod
    def from_model(cls, approval: ToolCallApproval, can_decide: bool) -> "ToolCallApprovalItem":
        """
        Return a request as the Approvals page shows it.

        :param approval: The request.
        :param can_decide: Whether the signed-in user may decide it.
        :returns: The item.
        """
        llmclient = approval.prompt.llmclient
        llmclient_name = llmclient.name if llmclient is not None else ""
        requested_by = approval.requested_by.username if approval.requested_by is not None else None
        item = cls(
            id=approval.pk,
            llmclient=llmclient_name,
            tool=approval.tool_name,
            resource=approval.resource_name,
            arguments=approval.arguments,
            requested_by=requested_by,
            status=approval.status,  # type: ignore[arg-type]
            created_at=approval.created_at,
            expires_at=approval.expires_at,
            decided_by=approval.decided_by_name(),
            decided_at=approval.decided_at,
            reason=approval.reason,
            can_decide=can_decide,
        )
        return item


class ToolCallApprovalPage(ToolCallApprovalsModel):
    """The requests that the signed-in user may decide, or decided, newest first."""

    objects: list[ToolCallApprovalItem]


class ToolCallApprovalDecisionRequest(ToolCallApprovalsModel):
    """An approver's decision, the body of a request to the decide endpoint."""

    decision: Literal["approve", "deny"]
    reason: str = Field(
        default="",
        max_length=MAXIMUM_REASON_LENGTH,
        description="A note for the LLM, which it reads with the decision.",
    )


class ToolCallApprovalDecisionResponse(ToolCallApprovalsModel):
    """The answer to a decision: the request, which a worker decides and whose prompt it then finishes."""

    approval: ToolCallApprovalItem


RESPONSE_MODELS: tuple[type[ToolCallApprovalsModel], ...] = (
    ToolCallApprovalPage,
    ToolCallApprovalDecisionRequest,
    ToolCallApprovalDecisionResponse,
)
"""The models whose JSON the api sends or reads, each a definition of the schema."""


def contract_schema() -> SmarterDictType:
    """
    Return the contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model.

    :returns: The schema.
    """
    _, schema = models_json_schema(
        [(model, "serialization") for model in RESPONSE_MODELS],
        title="Smarter tool call approvals api contract",
        description=(
            "The requests and responses of the web console's Approvals page. Generated from "
            "smarter.apps.backoffice.llmtool.approvals.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the contract's JSON Schema, as the text of ``tool-call-approvals.schema.json``.

    :returns: The schema, as indented JSON with sorted keys and a final newline.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "MAXIMUM_REASON_LENGTH",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "ToolCallApprovalDecisionRequest",
    "ToolCallApprovalDecisionResponse",
    "ToolCallApprovalItem",
    "ToolCallApprovalPage",
    "ToolCallApprovalStatus",
    "ToolCallApprovalsModel",
    "contract_schema",
    "contract_schema_json",
]
