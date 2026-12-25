"""All models for the Orchestrator app."""

from django.db import models

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .orchestrator import Orchestrator

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


class OrchestrationRunStatus(models.TextChoices):
    """Lifecycle status of an OrchestrationRun."""

    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    WAITING = "waiting", "Waiting"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"
    MAX_ITERATIONS_EXCEEDED = "max_iterations_exceeded", "Max Iterations Exceeded"


class OrchestrationRun(TimestampedModel):
    """A single execution of an Orchestrator against a concrete objective.

    The audit/trace root: one row per attempt to achieve an objective,
    independent of how many LLMClient invocations (OrchestrationSteps) it
    took to get there.
    """

    orchestrator = models.ForeignKey(
        Orchestrator,
        on_delete=models.CASCADE,
        related_name="runs",
    )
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
    result = models.JSONField(
        null=True,
        blank=True,
        help_text="Final output/artifact produced by the run, if any.",
    )
    error_message = models.TextField(null=True, blank=True)
    iteration_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Orchestration Run"
        verbose_name_plural = "Orchestration Runs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["orchestrator", "status"]),
        ]

    def __str__(self) -> str:
        return f"Run {self.pk} · {self.orchestrator.name} · {self.status}"


__all__ = ["OrchestrationRun"]
