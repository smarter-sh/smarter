"""
The :class:`OrchestratorHarness` model: an LLMClient's membership of an Orchestrator.

The Orchestrator's broker writes the rows from the ``harnesses`` of its manifest, and the runtime reads them to decide
which LLMClients answer, and in what order.
"""

from django.db import models

from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .orchestrator import Orchestrator

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


class OrchestratorHarness(TimestampedModel):
    """
    The membership of an LLMClient in an Orchestrator.

    It is the ``through`` model of
    :attr:`Orchestrator.llmclients <smarter.apps.backoffice.orchestrator.models.Orchestrator.llmclients>`. An LLMClient
    can belong to several Orchestrators, with a different role, position and configuration in each, so these are stored
    here rather than on the LLMClient. It belongs to one Orchestrator at most once.
    """

    class Role(models.TextChoices):
        """
        The part that an LLMClient plays in an Orchestrator.

        The values are those of the manifest's :class:`~smarter.apps.backoffice.orchestrator.enum.HarnessRole`.
        """

        PLANNER = "planner", "Planner"
        """It coordinates a ``supervisor`` run: it writes the plan, and evaluates the answers."""

        EXECUTOR = "executor", "Executor"
        """It works on the objective. This is the default."""

        CRITIC = "critic", "Critic"
        """It reviews the work of the others.

        The runtime treats it like an executor.
        """

        ROUTER = "router", "Router"
        """It coordinates a ``router`` run: it chooses the LLMClient that answers."""

        SUMMARIZER = "summarizer", "Summarizer"
        """It answers last, in any strategy, and writes the result from the answers of the others."""

        TOOL_CALLER = "tool_caller", "Tool Caller"
        """It calls tools for the others.

        The runtime treats it like an executor.
        """

    orchestrator = models.ForeignKey(
        Orchestrator,
        on_delete=models.CASCADE,
        related_name="harnesses",
    )
    """The Orchestrator.

    Deleting it deletes the membership.
    """

    llmclient = models.ForeignKey(
        LLMClient,
        on_delete=models.CASCADE,
        related_name="orchestrator_memberships",
    )
    """The LLMClient.

    Deleting it deletes the membership.
    """

    role = models.CharField(max_length=32, choices=Role, default=Role.EXECUTOR)
    """The part that the LLMClient plays."""

    execution_order = models.PositiveIntegerField(
        default=0,
        help_text="Relative ordering for sequential/supervisor strategies. Ignored for parallel/voting.",
    )
    is_active = models.BooleanField(default=True)
    """Whether the LLMClient takes part in runs.

    The runtime skips an inactive one.
    """

    config = models.JSONField(
        default=dict,
        blank=True,
        help_text="Per-membership overrides (e.g. temperature, system prompt fragment, tool allowlist).",
    )

    class Meta:
        verbose_name = "Orchestrator Harness"
        verbose_name_plural = "Orchestrator Harnesses"
        constraints = [
            models.UniqueConstraint(
                fields=["orchestrator", "llmclient"], name="orchestrator_orchestratorharness_unique"
            ),
        ]
        ordering = ["execution_order"]

    def __str__(self) -> str:
        """
        Return the membership as people read it.

        :returns: The Orchestrator, the LLMClient and its role.
        """
        return f"{self.orchestrator.name} · {self.llmclient} ({self.role})"
