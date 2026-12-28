"""
Enumerations of the values in an Orchestrator's manifest: its strategy, and the role of each LLMClient.

The Pydantic models of the manifest (:mod:`smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec`) use
them. The Django models have choices of their own with the same values,
:class:`~smarter.apps.backoffice.orchestrator.models.orchestrator.OrchestrationStrategy` and
:class:`OrchestratorHarness.Role <smarter.apps.backoffice.orchestrator.models.OrchestratorHarness.Role>`, so a new value
must be added in both places.
"""

from enum import Enum


class OrchestrationStrategy(str, Enum):
    """How an Orchestrator coordinates its LLMClients."""

    SEQUENTIAL = "sequential"
    """Every LLMClient answers, in order, and each receives the answers before its own."""

    PARALLEL = "parallel"
    """Every LLMClient answers the objective on its own."""

    SUPERVISOR = "supervisor"
    """A planner delegates the work to the others, and evaluates their answers."""

    ROUTER = "router"
    """An LLMClient with the role ``router`` chooses which one of the others answers."""

    SEMANTIC_ROUTER = "semantic_router"
    """The LLMClient whose example prompts are most similar to the objective answers."""

    VOTING = "voting"
    """At least two LLMClients answer, and vote on the result.

    It can be applied, but not run yet.
    """

    DEBATE = "debate"
    """At least two LLMClients debate the objective. It can be applied, but not run yet."""


class HarnessRole(str, Enum):
    """The part that an LLMClient plays in an Orchestrator."""

    PLANNER = "planner"
    """It coordinates a ``supervisor`` run: it writes the plan, and evaluates the answers."""

    EXECUTOR = "executor"
    """It works on the objective. This is the default."""

    CRITIC = "critic"
    """It reviews the work of the others.

    The runtime treats it like an executor.
    """

    ROUTER = "router"
    """It coordinates a ``router`` run: it chooses the LLMClient that answers."""

    SUMMARIZER = "summarizer"
    """It answers last, in any strategy, and writes the result from the answers of the others."""

    TOOL_CALLER = "tool_caller"
    """It calls tools for the others.

    The runtime treats it like an executor.
    """


__all__ = ["OrchestrationStrategy", "HarnessRole"]
