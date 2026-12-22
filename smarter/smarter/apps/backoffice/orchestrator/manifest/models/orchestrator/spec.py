"""Pydantic manifest spec for the Orchestrator SAM (Smarter API Manifest) resource."""

import os
from collections.abc import Sequence
from typing import Annotated, ClassVar, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from smarter.apps.backoffice.orchestrator.enum import HarnessRole, OrchestrationStrategy
from smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.const import (
    DEFAULT_ROUTE_THRESHOLD,
    MANIFEST_KIND,
    MAX_UTTERANCE_LENGTH,
    MAX_UTTERANCES,
)
from smarter.lib.manifest.models import AbstractSAMOwnedSpecBase
from smarter.lib.typing import SmarterDictType

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"

# --- Semantic routes ---------------------------------------------------

Utterance = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_UTTERANCE_LENGTH)]
"""An example prompt."""


class SAMOrchestratorHarnessRoute(BaseModel):
    """
    A harness's route in the ``semantic_router`` strategy, which its free-form ``config`` describes.

    The config's other keys, e.g. ``instructions``, are ignored.
    """

    model_config = ConfigDict(extra="ignore")

    utterances: list[Utterance] = Field(
        default_factory=list,
        max_length=MAX_UTTERANCES,
        description="Example prompts that this LLMClient answers.",
    )
    threshold: float = Field(
        default=DEFAULT_ROUTE_THRESHOLD,
        ge=0,
        le=1,
        description="The similarity to one of the utterances that an objective must reach.",
    )
    fallback: bool = Field(
        default=False, description="Whether this LLMClient answers the objectives that match no route."
    )


def parse_routes(configs: Sequence[tuple[str, JsonValue]]) -> list[SAMOrchestratorHarnessRoute]:
    """
    Return the routes of a ``semantic_router`` Orchestrator's harnesses, and check that they can choose.

    Each needs ``utterances``, or to be the one ``fallback``, and at least one needs ``utterances``. The manifest is
    checked with it, and so is each run, since a harness may have changed since its manifest was applied.

    :param configs: Each harness's LLMClient's name, and its ``config``.
    :returns: The routes, in the same order.
    :raises ValueError: If a config is invalid, or the routes can't choose.
    """
    routes: list[SAMOrchestratorHarnessRoute] = []
    fallbacks: list[str] = []
    has_utterances = False
    for name, config in configs:
        try:
            route = SAMOrchestratorHarnessRoute.model_validate(config or {})
        except ValidationError as e:
            error = e.errors()[0]
            field = ".".join(str(part) for part in error["loc"])
            raise ValueError(f"harness '{name}': config.{field}: {error['msg']}.") from e
        if route.fallback:
            fallbacks.append(name)
        if route.utterances:
            has_utterances = True
        elif not route.fallback:
            raise ValueError(
                f"strategy 'semantic_router' requires config.utterances, example prompts, or config.fallback: true, "
                f"of harness '{name}'."
            )
        routes.append(route)
    if not has_utterances:
        raise ValueError("strategy 'semantic_router' requires at least one harness with config.utterances.")
    if len(fallbacks) > 1:
        raise ValueError(f"strategy 'semantic_router' permits one fallback harness, not {len(fallbacks)}: {fallbacks}.")
    return routes


# --- Sub-blocks --------------------------------------------------------


class SAMOrchestratorHarnessConfig(BaseModel):
    """A single LLMClient (Harness) membership within the Orchestrator.

    Mirrors smarter.apps.backoffice.orchestrator.models.OrchestratorHarness. The
    llmClientName is a reference by name, not by primary key, resolved at
    apply time: in accountNumber's account if given, which may be another
    account, e.g. a department's, otherwise the nearest of the owner's account
    tree (ADR-036, ADR-037).
    """

    llmClientName: str = Field(description="Name of an existing LLMClient to attach as a Harness.")
    accountNumber: Optional[str] = Field(
        default=None,
        description=(
            "The account that the LLMClient belongs to, e.g. a department's, which the Orchestrator's owner must be "
            "able to read. Defaults to the nearest LLMClient of that name in the owner's account tree (ADR-036)."
        ),
    )
    role: HarnessRole = Field(
        default=HarnessRole.EXECUTOR,
        description=(
            "The part this LLMClient plays in the Orchestrator: planner, executor, critic, router, summarizer "
            "or tool_caller. The supervisor strategy needs a planner, and the router strategy a router."
        ),
    )
    executionOrder: int = Field(default=0, ge=0, description="Relative ordering for sequential/supervisor strategies.")
    isActive: bool = Field(
        default=True, description="Whether this LLMClient's membership in the Orchestrator is active."
    )
    config: SmarterDictType = Field(
        default_factory=dict,
        description=(
            "Per-membership overrides (e.g. temperature, system prompt fragment, tool allowlist). In the "
            "semantic_router strategy, it is also the LLMClient's route: utterances, a list of example prompts that "
            "it answers; threshold, the similarity to one of them that an objective must reach, from 0 to 1, "
            f"{DEFAULT_ROUTE_THRESHOLD} by default; and fallback, true for the one LLMClient that answers the "
            "objectives that match no route."
        ),
    )


# --- Top-level spec ------------------------------------------------------


class SAMOrchestratorSpecConfig(BaseModel):
    """Spec block for an Orchestrator SAM manifest.

    Mirrors smarter.apps.backoffice.orchestrator.models.Orchestrator. Consumed by the
    manifest controller to create/update the corresponding Orchestrator
    model instance and its OrchestratorHarness memberships.
    """

    strategy: OrchestrationStrategy = Field(
        default=OrchestrationStrategy.SEQUENTIAL,
        description=(
            "How the Orchestrator coordinates its LLMClients: sequential, parallel, supervisor, router, "
            "semantic_router, voting or debate. Supervisor needs a harness with role planner, router one with role "
            "router, semantic_router example prompts in each harness's config, and voting and debate at least two "
            "harnesses."
        ),
    )
    maxIterations: int = Field(default=10, ge=1, description="Upper bound on orchestration loop iterations.")
    isActive: bool = Field(default=True, description="Whether the Orchestrator is active.")
    harnesses: list[SAMOrchestratorHarnessConfig] = Field(
        ...,
        min_length=1,
        description="LLMClients (Harnesses) that participate in this Orchestrator.",
    )

    @field_validator("harnesses")
    @classmethod
    def validate_unique_llmclients(cls, v: list[SAMOrchestratorHarnessConfig]) -> list[SAMOrchestratorHarnessConfig]:
        """
        Reject harnesses that name the same LLMClient more than once.

        :param v: The harnesses.
        :returns: The harnesses, unchanged.
        :raises ValueError: when an ``llmClientName`` appears more than once.
        """
        # Mirrors the model's unique constraint on (orchestrator, llmclient) —
        # the same LLMClient can't be attached to an Orchestrator twice.
        names = [harness.llmClientName for harness in v]
        duplicates = {name for name in names if names.count(name) > 1}
        if duplicates:
            raise ValueError(f"Duplicate llmClientName(s) in harnesses: {sorted(duplicates)}")
        return v

    @model_validator(mode="after")
    def validate_strategy_role_requirements(self) -> "SAMOrchestratorSpecConfig":
        """
        Check that the harnesses suit the strategy.

        ``supervisor`` needs a ``planner`` harness, ``router`` needs a ``router`` harness, ``semantic_router``
        needs a route in the ``config`` of every active harness but the summarizer, and ``debate`` and ``voting``
        need at least two harnesses.

        :returns: The config, unchanged.
        :raises ValueError: when the harnesses do not meet the strategy's requirement.
        """
        roles = {harness.role for harness in self.harnesses}
        if self.strategy == OrchestrationStrategy.SUPERVISOR and HarnessRole.PLANNER not in roles:
            raise ValueError("strategy 'supervisor' requires at least one harness with role 'planner'.")
        if self.strategy == OrchestrationStrategy.ROUTER and HarnessRole.ROUTER not in roles:
            raise ValueError("strategy 'router' requires at least one harness with role 'router'.")
        if self.strategy == OrchestrationStrategy.SEMANTIC_ROUTER:
            configs = [
                (harness.llmClientName, harness.config)
                for harness in self.harnesses
                if harness.isActive and harness.role != HarnessRole.SUMMARIZER
            ]
            parse_routes(configs)
        if self.strategy in (OrchestrationStrategy.DEBATE, OrchestrationStrategy.VOTING) and len(self.harnesses) < 2:
            raise ValueError(f"strategy '{self.strategy.value}' requires at least two harnesses.")
        return self


class SAMOrchestratorSpec(AbstractSAMOwnedSpecBase):
    """Smarter API Orchestrator Manifest Orchestrator.spec."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMOrchestratorSpecConfig = Field(
        ..., description=f"{class_identifier}.config[object]. The configuration for the {MANIFEST_KIND}."
    )


__all__ = [
    "SAMOrchestratorHarnessRoute",
    "SAMOrchestratorSpec",
    "SAMOrchestratorSpecConfig",
    "SAMOrchestratorHarnessConfig",
    "parse_routes",
]
