"""
The plan of a ``supervisor`` run: the steps that its planner wrote, which come first, and what became of each.

A run keeps its plan in ``OrchestrationRun.plan``. A step that waits for no other may run beside others, so the plan, and
not the order in which it lists them, says what runs when. See :mod:`smarter.apps.backoffice.orchestrator.supervisor`.
"""

from collections.abc import Collection
from datetime import datetime
from enum import StrEnum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class PlanStepStatus(StrEnum):
    """What became of a plan's step."""

    PLANNED = "planned"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PlanProblemError(ValueError):
    """A plan that can't be carried out, with what the planner should correct."""


class OrchestrationPlanStep(BaseModel):
    """One step of a plan: what one assistant is asked."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., min_length=1, max_length=64, description="The step's own name in the plan, e.g. 3.")
    title: str = Field(..., min_length=1, max_length=200, description="What the step does, in a few words.")
    llmclient: str = Field(..., description="The name of the LLMClient that does it.")
    message: str = Field(..., min_length=1, description="What the LLMClient is asked.")
    after: list[str] = Field(default_factory=list, description="The keys of the steps that it builds on.")
    status: PlanStepStatus = Field(default=PlanStepStatus.PLANNED, description="What became of it.")
    started_at: Optional[datetime] = Field(default=None, description="When its LLMClient went to work on it.")
    ended_at: Optional[datetime] = Field(default=None, description="When it had finished.")
    answer: str = Field(default="", description="What the LLMClient answered, or why it failed.")
    is_reported: bool = Field(default=False, description="Whether the planner was told what became of it.")

    @property
    def seconds(self) -> Optional[int]:
        """How long it took, or None until it has finished."""
        if self.started_at is None or self.ended_at is None:
            return None
        elapsed = self.ended_at - self.started_at
        return round(elapsed.total_seconds())

    @property
    def is_finished(self) -> bool:
        """Whether it was carried out, well or not."""
        return self.status in (PlanStepStatus.SUCCEEDED, PlanStepStatus.FAILED)


class OrchestrationPlan(BaseModel):
    """The steps of a run, in the order in which the planner wrote them."""

    model_config = ConfigDict(extra="forbid")

    steps: list[OrchestrationPlanStep] = Field(default_factory=list)

    def step(self, key: str) -> Optional[OrchestrationPlanStep]:
        """
        Return the step of a key.

        :param key: The key.
        :returns: The step, or None.
        """
        for step in self.steps:
            if step.key == key:
                return step
        return None

    def with_status(self, status: PlanStepStatus) -> list[OrchestrationPlanStep]:
        """
        Return the steps of one status.

        :param status: The status.
        :returns: The steps, in the plan's order.
        """
        return [step for step in self.steps if step.status == status]

    def ready(self) -> list[OrchestrationPlanStep]:
        """
        Return the steps that may start now: those planned whose earlier steps all succeeded.

        :returns: The steps, in the plan's order.
        """
        succeeded = {step.key for step in self.with_status(PlanStepStatus.SUCCEEDED)}
        return [step for step in self.with_status(PlanStepStatus.PLANNED) if succeeded.issuperset(step.after)]

    def news(self) -> list[OrchestrationPlanStep]:
        """
        Return the finished steps that the planner hasn't been told about.

        :returns: The steps, in the plan's order.
        """
        return [step for step in self.steps if step.is_finished and not step.is_reported]

    def revise(self, steps: list[OrchestrationPlanStep], llmclients: Collection[str]) -> None:
        """
        Replace the steps that haven't started with those of a new plan.

        A new plan may repeat the steps that were carried out already, which are left as they are.

        :param steps: The new plan's steps.
        :param llmclients: The names of the LLMClients that may be asked.
        :raises PlanProblemError: If the new plan can't be carried out. The plan is then unchanged.
        """
        kept = [step for step in self.steps if step.status != PlanStepStatus.PLANNED]
        known = {step.key for step in kept}
        added = [step for step in steps if step.key not in known]
        if not added:
            raise PlanProblemError("The plan has no new step. To repeat one, give it a new key.")
        keys = [step.key for step in added]
        if len(set(keys)) != len(keys):
            raise PlanProblemError("Two steps of the plan have the same key.")
        for step in added:
            if step.llmclient not in llmclients:
                raise PlanProblemError(f"The step {step.key} named no assistant of this Orchestrator.")
        check_order(added, known)
        self.steps = kept + added

    def cancel(self) -> None:
        """Mark every step that isn't finished as cancelled."""
        for step in self.steps:
            if not step.is_finished:
                step.status = PlanStepStatus.CANCELLED


def check_order(steps: list[OrchestrationPlanStep], known: set[str]) -> None:
    """
    Check that steps can all be carried out, one after another.

    :param steps: The steps.
    :param known: The keys of the steps that come before all of them.
    :raises PlanProblemError: If a step waits for one that doesn't exist, or that waits for it in turn.
    """
    reached = set(known)
    waiting = list(steps)
    while waiting:
        possible = [step for step in waiting if reached.issuperset(step.after)]
        if not possible:
            keys = ", ".join(step.key for step in waiting)
            raise PlanProblemError(f"These steps wait for a step that doesn't exist, or for each other: {keys}.")
        reached.update(step.key for step in possible)
        waiting = [step for step in waiting if step not in possible]


__all__ = ["OrchestrationPlan", "OrchestrationPlanStep", "PlanProblemError", "PlanStepStatus"]
