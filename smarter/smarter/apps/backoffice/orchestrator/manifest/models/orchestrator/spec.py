"""
The ``spec`` section of an Orchestrator manifest: its LLMClients, and the strategy that coordinates them.

The models check what the strategy requires, e.g. that ``supervisor`` has a planner, so that a manifest that cannot work
is refused when it is applied. :func:`parse_routes` checks the routes of ``semantic_router``, for the manifest and again
for each run.
"""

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
from smarter.apps.core.manifest.models import AbstractSAMOwnedSpecBase
from smarter.lib.typing import SmarterDictType

from .const import (
    DEFAULT_ROUTE_THRESHOLD,
    MANIFEST_KIND,
    MAX_UTTERANCE_LENGTH,
    MAX_UTTERANCES,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
"""The module's name, without its extension."""

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in validation errors: ``Orchestrator.spec``."""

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
        description="Examples of the prompts that this LLMClient should answer.",
    )
    threshold: float = Field(
        default=DEFAULT_ROUTE_THRESHOLD,
        ge=0,
        le=1,
        description="The similarity to one of the utterances that an objective must reach, from 0 to 1.",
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
    """
    One of the LLMClients of an Orchestrator, and its role.

    ``llmClientName`` is resolved when the manifest is applied: in the account of ``accountNumber`` if it is given,
    and otherwise to the nearest LLMClient of that name in the owner's account tree (ADR-036, ADR-037).
    """

    llmClientName: str = Field(description="The name of the LLMClient.")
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
    executionOrder: int = Field(
        default=0,
        ge=0,
        description=(
            "The position of the LLMClient in the order in which they run. Used by the sequential and supervisor "
            "strategies."
        ),
    )
    isActive: bool = Field(default=True, description="Whether the LLMClient takes part. An inactive one is skipped.")
    config: SmarterDictType = Field(
        default_factory=dict,
        description=(
            "Settings that apply to the LLMClient only in this Orchestrator, e.g. its temperature. In the "
            "semantic_router strategy, they include the LLMClient's route: utterances, a list of example prompts that "
            "it answers; threshold, the similarity to one of them that an objective must reach, from 0 to 1, "
            f"{DEFAULT_ROUTE_THRESHOLD} by default; and fallback, true for the one LLMClient that answers the "
            "objectives that match no route."
        ),
    )


# --- Top-level spec ------------------------------------------------------


class SAMOrchestratorSpecConfig(BaseModel):
    """
    The LLMClients of an Orchestrator, and the strategy that coordinates them.

    Some strategies require particular roles: ``supervisor`` a planner, and ``router`` a router. ``voting`` and
    ``debate`` require at least two LLMClients.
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
    maxIterations: int = Field(
        default=10, ge=1, description="The largest number of iterations before the Orchestrator stops."
    )
    isActive: bool = Field(default=True, description="Whether the Orchestrator can be run.")
    harnesses: list[SAMOrchestratorHarnessConfig] = Field(
        ...,
        min_length=1,
        description="The LLMClients that work together, and the role of each.",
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
    """The ``spec`` of an Orchestrator manifest, whose ``config`` lists the LLMClients and their strategy."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMOrchestratorSpecConfig = Field(
        ..., description="The LLMClients that work together, and the strategy that coordinates them."
    )


__all__ = [
    "SAMOrchestratorHarnessRoute",
    "SAMOrchestratorSpec",
    "SAMOrchestratorSpecConfig",
    "SAMOrchestratorHarnessConfig",
    "parse_routes",
]
