"""Enums for the Orchestrator SAM (Smarter API Manifest) resource.

Mirrors smarter.apps.backoffice.llmhost.enum: plain str Enums for the Pydantic
manifest layer, kept separate from (but value-aligned with) the Django
TextChoices on smarter.apps.backoffice.orchestrator.models.
"""

from enum import Enum


class OrchestrationStrategy(str, Enum):
    """How an Orchestrator coordinates its LLMClients."""

    # The values are the choices of the model's OrchestrationStrategy, in models/orchestrator.py.
    SEQUENTIAL = "sequential"
    PARALLEL = "parallel"
    SUPERVISOR = "supervisor"
    ROUTER = "router"
    SEMANTIC_ROUTER = "semantic_router"
    VOTING = "voting"
    DEBATE = "debate"


class HarnessRole(str, Enum):
    """The part that an LLMClient plays in an Orchestrator."""

    # The values are the choices of OrchestratorHarness.Role, in models/.
    PLANNER = "planner"
    EXECUTOR = "executor"
    CRITIC = "critic"
    ROUTER = "router"
    SUMMARIZER = "summarizer"
    TOOL_CALLER = "tool_caller"


__all__ = ["OrchestrationStrategy", "HarnessRole"]
