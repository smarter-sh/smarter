"""
The plan of a ``supervisor`` run: its steps, their dependencies, and the status and answer of each.

The run's planner, an LLMClient, writes the plan, which is stored in ``OrchestrationRun.plan``. The order of execution
is determined by the dependencies between steps (:attr:`OrchestrationPlanStep.after`) rather than by their order in the
list: steps that do not depend on each other may run concurrently. See
:mod:`smarter.apps.backoffice.orchestrator.supervisor` for the execution of a plan.
"""

from collections.abc import Collection
from datetime import datetime
from enum import StrEnum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class PlanStepStatus(StrEnum):
    """The status of a step in a plan."""

    PLANNED = "planned"
    """The step has not started."""

    RUNNING = "running"
    """The step's task is queued or running."""

    SUCCEEDED = "succeeded"
    """The LLMClient answered."""

    FAILED = "failed"
    """The LLMClient did not answer."""

    CANCELLED = "cancelled"
    """The run ended before the step did."""


class PlanProblemError(ValueError):
    """
    Raised when a plan cannot be executed.

    The message is sent to the planner, and describes what it must correct.
    """


class OrchestrationPlanStep(BaseModel):
    """A step in a plan: a single request to one LLMClient."""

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
        """Return the step's duration, rounded to the nearest second, or None if it has not finished."""
        if self.started_at is None or self.ended_at is None:
            return None
        elapsed = self.ended_at - self.started_at
        return round(elapsed.total_seconds())

    @property
    def is_finished(self) -> bool:
        """Return whether the step has been executed, whether it succeeded or failed."""
        return self.status in (PlanStepStatus.SUCCEEDED, PlanStepStatus.FAILED)


class OrchestrationPlan(BaseModel):
    """The steps of a run, in the order in which the planner listed them."""

    model_config = ConfigDict(extra="forbid")

    steps: list[OrchestrationPlanStep] = Field(default_factory=list)

    def step(self, key: str) -> Optional[OrchestrationPlanStep]:
        """
        Look up a step by its key.

        :param key: The step's key.
        :returns: The step, or None if the plan has no step with that key.
        """
        for step in self.steps:
            if step.key == key:
                return step
        return None

    def with_status(self, status: PlanStepStatus) -> list[OrchestrationPlanStep]:
        """
        Return the steps that have a given status.

        :param status: The status.
        :returns: The matching steps, in the plan's order.
        """
        return [step for step in self.steps if step.status == status]

    def ready(self) -> list[OrchestrationPlanStep]:
        """
        Return the steps that are ready to start: planned steps whose dependencies have all succeeded.

        :returns: The steps, in the plan's order.
        """
        succeeded = {step.key for step in self.with_status(PlanStepStatus.SUCCEEDED)}
        return [step for step in self.with_status(PlanStepStatus.PLANNED) if succeeded.issuperset(step.after)]

    def news(self) -> list[OrchestrationPlanStep]:
        """
        Return the finished steps whose outcome has not yet been reported to the planner.

        :returns: The steps, in the plan's order.
        """
        return [step for step in self.steps if step.is_finished and not step.is_reported]

    def revise(self, steps: list[OrchestrationPlanStep], llmclients: Collection[str]) -> None:
        """
        Replace the steps that have not started with those of a revised plan.

        The revised plan may repeat steps that have already started. These are identified by their keys, and are left
        unchanged.

        :param steps: The steps of the revised plan.
        :param llmclients: The names of the LLMClients to which steps may be assigned.
        :raises PlanProblemError: If the revised plan is not valid, in which case the existing plan is unchanged.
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
        """Mark every unfinished step as cancelled."""
        for step in self.steps:
            if not step.is_finished:
                step.status = PlanStepStatus.CANCELLED


def check_order(steps: list[OrchestrationPlanStep], known: set[str]) -> None:
    """
    Verify that the dependencies between steps can be satisfied.

    :param steps: The steps to verify.
    :param known: The keys of the steps that already exist in the plan, on which the new steps may depend.
    :raises PlanProblemError: If a step depends on one that does not exist, or the dependencies are circular.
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
