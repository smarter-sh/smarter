"""
The contract of the LLMHosts report: the JSON of its api, as Pydantic models.

The web console's Reports page reports on an organization's LLMHosts from :class:`LLMHostsReport`: each LLMHost, with
its status and cost now, and what it did over a range of days; each LLMHostCompute, with what its nodes cost over the
range; the cost by day, week or month; and the latest events.

An LLMHost's own cost is an estimate, its share of its compute's node for as long as it has run. What Smarter charges is
the nodes, to their compute, every hour. Its api, :mod:`smarter.apps.backoffice.llmhost.api.web.reports.views`, builds
every response from these models. The JSON is camelCase.

``manage.py export_llmhost_reports_schema`` writes the models' JSON Schema to ``llmhost-reports.schema.json``, beside
this module, from which the web console generates its TypeScript types (``make llmhost-reports-contract``). A test fails
if the committed schema is out of date.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field
from pydantic.json_schema import models_json_schema

from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.reports.contract import Granularity, UsageReportModel, UsageScope
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "llmhost-reports.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("llmhost-reports.schema.json")
"""The ``$id`` of the committed JSON Schema."""

MAX_EVENTS = 50
"""The most events that the report lists."""

LLMHostReportStatus = Literal[
    "provisioning", "pending", "downloading", "deploying", "active", "degraded", "inactive", "error"
]
"""An LLMHost's status: :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostStatusEnum`."""

LLMHostReportEventType = Literal["launched", "status_changed", "destroyed", "nodes_scaled", "error"]
"""The type of an LLMHost's event: :class:`~smarter.apps.backoffice.llmhost.manifest.enum.SAMLLMHostEventType`."""


class LLMHostsQuery(UsageReportModel):
    """The LLMHosts report that a request asks for: its query string."""

    granularity: Granularity = "day"
    start: Optional[date] = Field(default=None, description="The range's first day. By default, from the granularity.")
    end: Optional[date] = Field(default=None, description="The range's last day. By default, today.")


class LLMHostReportRow(UsageReportModel):
    """One LLMHost: what it is now, and what it did over the report's range."""

    llmhost_id: int
    name: str
    username: str = Field(..., description="Its owner.")
    company_name: str = Field(..., description="Its owner's account.")
    status: LLMHostReportStatus
    engine: str = Field(..., description="Its inference server, e.g. vllm.")
    model: str = Field(..., description="The model that it serves, or empty.")
    compute: Optional[str] = Field(..., description="The name of its LLMHostCompute, or null.")
    replicas: int
    ready_replicas: int
    gpus: int = Field(..., description="The GPUs that it uses now: none while it isn't deployed.")
    gpu_type: str = Field(..., description="Their type, e.g. L4, or empty.")
    deployed_at: Optional[datetime] = Field(..., description="When it was last launched, or null for never.")
    uptime_hours: Optional[float] = Field(..., description="How long ago that was, or null while it isn't deployed.")
    cost_per_hour: Optional[float] = Field(
        ..., description="What its replicas cost per hour while it is deployed, in USD, or null if it has no price."
    )
    estimated_cost: Optional[float] = Field(
        ..., description="Its estimated cost since it was last launched, in USD, or null."
    )
    launches: int = Field(..., description="How often it was launched in the range.")
    errors: int = Field(..., description="How many errors it had in the range.")
    hours_deployed: float = Field(..., description="The hours of the range that it was deployed, by its events.")
    hours_serving: float = Field(
        ..., description="The hours of the range that it was active, or degraded, by its events."
    )


class LLMHostComputeRow(UsageReportModel):
    """One LLMHostCompute, a kind of node that LLMHosts run on, and what its nodes cost over the report's range."""

    compute_id: int
    name: str
    username: str = Field(..., description="Its owner, who is charged for its nodes.")
    company_name: str = Field(..., description="Its owner's account.")
    instance_type: str
    ready_nodes: int
    max_nodes: int
    price_per_hour: Optional[float] = Field(
        ..., description="The price of a node per hour, in USD, or null for none: its nodes aren't charged."
    )
    llmhosts: int = Field(..., description="The LLMHosts that name it, of any owner.")
    hours_charged: int = Field(..., description="The hours of the range that it had a node that was charged.")
    cost: float = Field(..., description="What its nodes were charged over the range, in USD.")


class LLMHostCostPeriod(UsageReportModel):
    """What the computes' nodes were charged in one period."""

    start: date = Field(..., description="The period's first day.")
    end: date = Field(..., description="The period's last day.")
    cost: float = Field(default=0.0, description="In USD.")


class LLMHostReportEvent(UsageReportModel):
    """One event of an LLMHost."""

    event_id: int
    created_at: datetime
    llmhost_id: Optional[int] = Field(..., description="The LLMHost's id, or null if it was deleted.")
    name: str = Field(..., description="The LLMHost's name.")
    event_type: LLMHostReportEventType
    status: LLMHostReportStatus = Field(..., description="The LLMHost's status, after the event.")
    message: str


class LLMHostReportTotals(UsageReportModel):
    """The report's LLMHosts and computes, added up."""

    llmhosts: int = 0
    deployed: int = Field(default=0, description="Those that are deployed now.")
    active: int = Field(default=0, description="Those whose replicas are all ready now.")
    in_error: int = Field(default=0, description="Those whose status is error now.")
    gpus: int = 0
    cost_per_hour: float = Field(default=0.0, description="What the deployed LLMHosts cost per hour now, in USD.")
    launches: int = 0
    errors: int = 0
    compute_cost: float = Field(default=0.0, description="What the computes' nodes were charged, in USD.")


class LLMHostsReport(UsageReportModel):
    """The LLMHosts and LLMHostComputes of the users whom the signed-in user may see."""

    scope: UsageScope
    granularity: Granularity
    start: date
    end: date
    totals: LLMHostReportTotals
    periods: list[LLMHostCostPeriod] = Field(..., description="Every period of the range, oldest first.")
    llmhosts: list[LLMHostReportRow] = Field(..., description="Those in error, the others that are deployed, the rest.")
    computes: list[LLMHostComputeRow] = Field(..., description="The computes, the costliest first.")
    events: list[LLMHostReportEvent] = Field(
        ..., description=f"The range's latest events, newest first, at most {MAX_EVENTS}."
    )
    event_count: int = Field(..., description="How many events the range has.")


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (LLMHostsReport,)
"""The api's responses, whose schemas describe what the api sends.

Their dependencies are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (LLMHostsQuery,)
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
        title="Smarter LLMHost reports api contract",
        description=(
            "The request and response of the LLMHosts report. Generated from "
            "smarter.apps.backoffice.llmhost.api.web.reports.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the contract's JSON Schema, as the text of ``llmhost-reports.schema.json``.

    :returns: The schema, as indented JSON with sorted keys and a final newline.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "MAX_EVENTS",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "LLMHostComputeRow",
    "LLMHostCostPeriod",
    "LLMHostReportEvent",
    "LLMHostReportEventType",
    "LLMHostReportRow",
    "LLMHostReportStatus",
    "LLMHostReportTotals",
    "LLMHostsQuery",
    "LLMHostsReport",
    "contract_schema",
    "contract_schema_json",
]
