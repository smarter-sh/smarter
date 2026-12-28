"""
The :class:`Orchestrator` model, and the strategies with which it coordinates its LLMClients.

An Orchestrator is a SAM resource: a manifest of the kind Orchestrator creates and updates it.
"""

from django.core.validators import MinValueValidator
from django.db import models

from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


class OrchestrationStrategy(models.TextChoices):
    """
    How an Orchestrator coordinates its LLMClients.

    The values are those of the manifest's :class:`smarter.apps.backoffice.orchestrator.enum.OrchestrationStrategy`.
    :data:`~smarter.apps.backoffice.orchestrator.runtime.SUPPORTED_STRATEGIES` lists those that can run.
    """

    SEQUENTIAL = "sequential", "Sequential"
    """Every LLMClient answers, in order, and each receives the answers before its own."""

    PARALLEL = "parallel", "Parallel"
    """Every LLMClient answers the objective on its own."""

    SUPERVISOR = "supervisor", "Supervisor / Worker"
    """A planner delegates the work to the others, and evaluates their answers."""

    ROUTER = "router", "Router"
    """An LLMClient with the role ``router`` chooses which one of the others answers."""

    SEMANTIC_ROUTER = "semantic_router", "Semantic Router"
    """The LLMClient whose example prompts are most similar to the objective answers."""

    VOTING = "voting", "Voting / Consensus"
    """At least two LLMClients answer, and vote on the result.

    It can be applied, but not run yet.
    """

    DEBATE = "debate", "Debate"
    """At least two LLMClients debate the objective. It can be applied, but not run yet."""


class Orchestrator(MetaDataWithOwnershipModel):
    """
    Several LLMClients that work together on an objective, and the strategy that coordinates them.

    An Orchestrator can be used any number of times. Each LLMClient's role and order are in its
    :class:`~smarter.apps.backoffice.orchestrator.models.OrchestratorHarness`, and each attempt at an objective is an
    :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`. A user profile has at most one Orchestrator
    of a name.

    .. code-block:: python

        orchestrator = Orchestrator.objects.get(user_profile=user_profile, name="board_pack")
        run = queue_execute_orchestration_run(orchestrator, user_profile, "Prepare the board pack for Q4 2025.")
    """

    strategy = models.CharField(
        max_length=32,
        choices=OrchestrationStrategy,
        default=OrchestrationStrategy.SEQUENTIAL,
        help_text="Coordination pattern used to sequence/parallelize member LLMClients.",
    )
    llmclients = models.ManyToManyField(
        LLMClient,
        through="OrchestratorHarness",
        related_name="orchestrators",
        help_text="LLMClients (Harnesses) available to this Orchestrator.",
    )
    max_iterations = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(1)],
        help_text="Upper bound on orchestration loop iterations; a runaway guard.",
    )
    is_active = models.BooleanField(default=True)
    """Whether the Orchestrator can be run."""

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Orchestrators"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="orchestrator_orchestrator_unique"),
        ]

    def __str__(self) -> str:
        """
        Return the Orchestrator's name.

        :returns: The name.
        """
        return f"{self.name}"


__all__ = [
    "OrchestrationStrategy",
    "Orchestrator",
]
