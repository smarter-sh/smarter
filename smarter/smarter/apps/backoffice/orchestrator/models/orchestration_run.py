"""
The :class:`OrchestrationRun` model: one attempt of an Orchestrator at an objective, and its status.

:func:`~smarter.apps.backoffice.orchestrator.tasks.queue.queue_execute_orchestration_run` creates a run, and
:mod:`smarter.apps.backoffice.orchestrator.runtime` executes it. Its steps are
:class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationStep` rows.
"""

from django.db import models

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .orchestrator import Orchestrator

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


class OrchestrationRunStatus(models.TextChoices):
    """
    The status of a run, from its request to its end.

    A run starts ``pending``, becomes ``running``, and may alternate between ``running`` and ``waiting``. The other
    statuses are final.
    """

    PENDING = "pending", "Pending"
    """The run is recorded, and its task is queued."""

    RUNNING = "running", "Running"
    """A worker has started the run."""

    WAITING = "waiting", "Waiting"
    """The run waits for the user who started it to answer a question."""

    SUCCEEDED = "succeeded", "Succeeded"
    """The run has a result."""

    FAILED = "failed", "Failed"
    """The run ended with an error, or its worker stopped."""

    CANCELLED = "cancelled", "Cancelled"
    """The user cancelled the run."""

    MAX_ITERATIONS_EXCEEDED = "max_iterations_exceeded", "Max Iterations Exceeded"
    """The run took as many steps as the Orchestrator's ``max_iterations`` allows, without finishing."""


class OrchestrationRun(TimestampedModel):
    """
    One attempt of an Orchestrator at an objective.

    It holds what was asked, who asked, and what came of it. Each call of an LLMClient that the run makes is an
    :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationStep`.
    """

    orchestrator = models.ForeignKey(
        Orchestrator,
        on_delete=models.CASCADE,
        related_name="runs",
    )
    """The Orchestrator.

    Deleting it deletes its runs.
    """

    objective = models.TextField(
        help_text="Natural-language statement of the agentic objective for this run.",
    )
    started_by = models.ForeignKey(
        UserProfile,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="orchestration_runs",
        help_text=(
            "The user profile that started the run, who may use every harness LLMClient, and is each step's acting "
            "user (ADR-037). Each step runs as its LLMClient's owner. Null after that profile is deleted."
        ),
    )
    prompt = models.ForeignKey(
        Prompt,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="orchestration_runs",
        help_text=(
            "The conversation that started the run, whose person can answer the planner's questions, and pays for the "
            "run. The run is deleted with it. Null for a run that the api started."
        ),
    )
    plan = models.JSONField(
        null=True,
        blank=True,
        help_text="The steps that a supervisor's planner wrote, and what became of each, as an OrchestrationPlan.",
    )
    question = models.TextField(
        blank=True,
        default="",
        help_text="What a waiting run asks the person who started it, or empty.",
    )
    status = models.CharField(
        max_length=32,
        choices=OrchestrationRunStatus,
        default=OrchestrationRunStatus.PENDING,
    )
    """The run's status: see :class:`OrchestrationRunStatus`."""

    result = models.JSONField(
        null=True,
        blank=True,
        help_text="Final output/artifact produced by the run, if any.",
    )
    error_message = models.TextField(null=True, blank=True)
    """Why the run failed, or None."""

    iteration_count = models.PositiveIntegerField(default=0)
    """How many steps the run has started, which the Orchestrator's ``max_iterations`` limits."""

    started_at = models.DateTimeField(null=True, blank=True)
    """When a worker started the run, or None while it is pending."""

    completed_at = models.DateTimeField(null=True, blank=True)
    """When the run ended, or None until then."""

    created_at = models.DateTimeField(auto_now_add=True)
    """When the run was requested."""

    updated_at = models.DateTimeField(auto_now=True)
    """When the row was last saved.

    A run that stays unchanged too long is taken for lost.
    """

    class Meta:
        verbose_name = "Orchestration Run"
        verbose_name_plural = "Orchestration Runs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["orchestrator", "status"]),
        ]

    def __str__(self) -> str:
        """
        Return the run as people read it.

        :returns: The run's id, its Orchestrator and its status.
        """
        return f"Run {self.pk} · {self.orchestrator.name} · {self.status}"


__all__ = ["OrchestrationRun"]
