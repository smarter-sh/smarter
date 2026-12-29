"""
The :class:`OrchestrationStep` model: one call of an LLMClient in a run.

:class:`~smarter.apps.backoffice.orchestrator.runtime.RunContext` writes the rows as it executes a run.
"""

from django.db import models

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .orchestration_harness import OrchestratorHarness
from .orchestration_run import OrchestrationRun

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


class OrchestrationStep(TimestampedModel):
    """
    One call of an LLMClient in an :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`.

    It records which harness was called, its position in the run, and whether the call succeeded. The messages, tokens
    and charges belong to :attr:`prompt`, the chat session of the call, and are not copied here.
    """

    class StepStatus(models.TextChoices):
        """
        The status of a step.

        A step is ``running`` from its creation until its LLMClient answers or fails.
        """

        RUNNING = "running", "Running"
        """The LLMClient was called, and has not answered."""

        SUCCEEDED = "succeeded", "Succeeded"
        """The LLMClient answered."""

        FAILED = "failed", "Failed"
        """The LLMClient did not answer, a budget was used up, or the worker stopped."""

        SKIPPED = "skipped", "Skipped"
        """The step was not executed.

        The runtime does not set this status.
        """

    run = models.ForeignKey(
        OrchestrationRun,
        on_delete=models.CASCADE,
        related_name="steps",
    )
    """The run.

    Deleting it deletes its steps.
    """

    harness = models.ForeignKey(
        OrchestratorHarness,
        on_delete=models.CASCADE,
        related_name="steps",
        help_text="Which Orchestrator/LLMClient membership executed this step.",
    )
    prompt = models.ForeignKey(
        Prompt,  # adjust to match LLMClient's actual execution-tracking model
        on_delete=models.CASCADE,
        related_name="orchestration_steps",
        help_text=(
            "The underlying LLMClient execution record (input/output, tokens, latency). "
            "OrchestrationStep only adds the run/sequence context on top of it."
        ),
    )
    sequence = models.PositiveIntegerField(
        help_text="Ordinal position of this step within the run.",
    )
    status = models.CharField(max_length=16, choices=StepStatus, default=StepStatus.SUCCEEDED)
    """The step's status: see :class:`StepStatus`."""

    error_message = models.TextField(
        null=True,
        blank=True,
        help_text="Orchestration-level failure reason (e.g. bad handoff), distinct from any error on the execution record itself.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    """When the step started."""

    class Meta:
        verbose_name = "Orchestration Step"
        verbose_name_plural = "Orchestration Steps"
        constraints = [
            models.UniqueConstraint(fields=["run", "sequence"], name="orchestrator_orchestrationstep_unique"),
        ]
        ordering = ["run", "sequence"]

    def __str__(self) -> str:
        """
        Return the step as people read it.

        :returns: The step's id, its position in the run and its harness.
        """
        return f"{self.id} · step {self.sequence} · {self.harness}"  # type: ignore


__all__ = ["OrchestrationStep"]
