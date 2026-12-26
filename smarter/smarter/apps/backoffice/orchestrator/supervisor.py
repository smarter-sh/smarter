"""
Execute the plan of a ``supervisor`` run, in which a planner delegates work to assistants and evaluates their answers.

The planner and the assistants are LLMClients. Each step of the plan is a separate Celery task, so independent steps run
concurrently, up to :data:`~smarter.apps.backoffice.orchestrator.const.MAX_STEPS_AT_ONCE`, and a run does not occupy a
worker between tasks:

.. code-block:: text

    take_turn()              the planner returns a plan, a question, or the final result
      start_steps()          queue the steps whose dependencies have succeeded
        carry_out_plan_step()  send one step to its assistant, save the answer, and call start_steps() again
      continue_run()         when no step is running or ready, report the outcomes to the planner with take_turn()

``take_turn()``, ``carry_out_plan_step()`` and ``continue_run()`` are functions of
:mod:`smarter.apps.backoffice.orchestrator.runtime`.

When the planner asks a question of the user who started the run, the run's status is ``waiting`` until
:func:`answer_run` resumes it. Because several workers may process the same run, its row is locked for every change to its
plan or status.
"""

from typing import Optional

from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .const import MAX_STEPS_AT_ONCE
from .models import OrchestrationRun
from .models.orchestration_run import OrchestrationRunStatus
from .plan import (
    OrchestrationPlan,
    OrchestrationPlanStep,
    PlanProblemError,
    PlanStepStatus,
)
from .signals import (
    orchestration_plan_changed,
    orchestration_run_answered,
    orchestration_run_finished,
    orchestration_run_waiting,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])

UNFINISHED = (OrchestrationRunStatus.PENDING, OrchestrationRunStatus.RUNNING, OrchestrationRunStatus.WAITING)
"""The statuses of a run that has not ended."""

PROTOCOL = (
    'Answer with only JSON. To have work done: {"plan": [{"key": "1", "title": "<what the assistant is doing, in a few words, e.g. Writing the tests>", '
    '"assistant": "<the assistant\'s name>", "message": "<what to ask it>", "after": ["<the key of a step that it builds '
    'on>"]}]}. Steps that wait for no other run at the same time, and each is given the answers of the steps that it '
    "builds on. You are told when all of them have ended. A new plan replaces the steps that haven't started. To ask one "
    'assistant one thing: {"next": "<the assistant\'s name>", "message": "<what to ask it>"}. When the objective is '
    'achieved, or can\'t be: {"done": true, "result": "<the final answer>"}.'
)
"""The response format that the planner must follow, which is included in every message to it."""

QUESTION_PROTOCOL = (
    'When you can\'t go on without the person who started this: {"question": "<what to ask them>"}. Ask only what nobody '
    "else can answer."
)
"""The additional response format with which the planner asks the user a question.

It is offered only in a run that was started from a conversation, because no user is available to answer in any other.
"""


class RunNotWaitingError(Exception):
    """Raised when an answer is submitted to a run that is not waiting for one."""


def protocol(run: OrchestrationRun) -> str:
    """
    Return the response format to send to a run's planner.

    :param run: The run.
    :returns: :data:`PROTOCOL`, followed by :data:`QUESTION_PROTOCOL` if the run was started from a conversation.
    """
    if run.prompt_id is None:  # type: ignore[attr-defined]
        return PROTOCOL
    return f"{PROTOCOL} {QUESTION_PROTOCOL}"


def plan_of(run: OrchestrationRun) -> OrchestrationPlan:
    """
    Return a run's plan.

    :param run: The run.
    :returns: The plan, which is empty until the planner has written one.
    """
    return OrchestrationPlan.model_validate(run.plan or {})


def save_plan(run: OrchestrationRun, plan: OrchestrationPlan) -> None:
    """
    Save a run's plan, and send the ``orchestration_plan_changed`` signal.

    The caller must hold the lock on the run's row.

    :param run: The run.
    :param plan: The plan.
    """
    run.plan = plan.model_dump(mode="json")
    run.save(update_fields=["plan", "updated_at"])
    orchestration_plan_changed.send(sender=save_plan, run=run)


def locked_run(run_id: int) -> Optional[OrchestrationRun]:
    """
    Lock the row of a run that is in progress.

    The caller must be in a transaction, which holds the lock until it ends.

    :param run_id: The id of the run.
    :returns: The run, or None if it does not exist or its status is not ``running``.
    """
    runs = OrchestrationRun.objects.select_for_update().filter(pk=run_id, status=OrchestrationRunStatus.RUNNING)
    return runs.first()


def planned_step(entry: object) -> OrchestrationPlanStep:
    """
    Parse a step of a plan from the planner's response.

    :param entry: The step's decoded JSON.
    :returns: The step.
    :raises PlanProblemError: If the entry is not a valid step.
    """
    if not isinstance(entry, dict):
        raise PlanProblemError("A step of the plan is not an object.")
    after = entry.get("after") or []
    if not isinstance(after, list):
        after = [after]
    message = str(entry.get("message") or "")
    try:
        return OrchestrationPlanStep(
            key=str(entry.get("key") or ""),
            title=str(entry.get("title") or message)[:200],
            llmclient=str(entry.get("assistant") or "").strip(),
            message=message,
            after=[str(key) for key in after],
        )
    except ValidationError as e:
        fields = ", ".join(str(error["loc"][0]) for error in e.errors())
        raise PlanProblemError(f"A step of the plan has no valid {fields}.") from e


def planned_steps(
    run: OrchestrationRun, plan: OrchestrationPlan, decision: SmarterDictType
) -> list[OrchestrationPlanStep]:
    """
    Parse the steps in the planner's response, which contains either a plan or a single request to one assistant.

    :param run: The run.
    :param plan: The run's current plan.
    :param decision: The planner's decoded response.
    :returns: The steps. A single request is converted to a plan of one step.
    :raises PlanProblemError: If the response contains no steps, or a step is not valid.
    """
    entries = decision.get("plan")
    if isinstance(entries, list) and entries:
        return [planned_step(entry) for entry in entries]
    if "next" not in decision:
        raise PlanProblemError("That answer named no assistant of this Orchestrator, and didn't finish.")
    message = str(decision.get("message") or run.objective)
    key = f"next-{len(plan.steps) + 1}"
    return [planned_step({"key": key, "assistant": decision["next"], "message": message})]


def adopt_plan(run_id: int, decision: SmarterDictType, llmclients: list[str]) -> None:
    """
    Update a run's plan with the steps in the planner's response.

    This has no effect if the run is no longer in progress.

    :param run_id: The id of the run.
    :param decision: The planner's decoded response.
    :param llmclients: The names of the assistants to which steps may be assigned.
    :raises PlanProblemError: If the resulting plan is not valid.
    """
    with transaction.atomic():
        run = locked_run(run_id)
        if run is None:
            return
        plan = plan_of(run)
        plan.revise(planned_steps(run, plan, decision), llmclients)
        save_plan(run, plan)


def start_steps(run_id: int) -> None:
    """
    Queue the steps that are ready to start, or the planner's next turn if no step is running or ready.

    This has no effect if the run is no longer in progress.

    :param run_id: The id of the run.
    """
    # pylint: disable=import-outside-toplevel
    from .tasks.queue import queue_carry_out_plan_step, queue_continue_orchestration_run

    with transaction.atomic():
        run = locked_run(run_id)
        if run is None:
            return
        plan = plan_of(run)
        running = plan.with_status(PlanStepStatus.RUNNING)
        starting = plan.ready()[: MAX_STEPS_AT_ONCE - len(running)]
        for step in starting:
            step.status = PlanStepStatus.RUNNING
            step.started_at = timezone.now()
            queue_carry_out_plan_step(run_id, step.key)
        if starting:
            save_plan(run, plan)
        elif not running:
            queue_continue_orchestration_run(run_id)


def ask_person(run_id: int, question: str) -> None:
    """
    Suspend a run until the user who started it answers a question.

    Sends the ``orchestration_run_waiting`` signal.

    :param run_id: The id of the run.
    :param question: The planner's question.
    """
    with transaction.atomic():
        run = locked_run(run_id)
        if run is None:
            return
        run.status = OrchestrationRunStatus.WAITING
        run.question = question
        run.save(update_fields=["status", "question", "updated_at"])
    orchestration_run_waiting.send(sender=ask_person, run=run)


def answer_run(run_id: int, answer: str) -> None:
    """
    Resume a waiting run with the user's answer.

    Queues the planner's next turn, and sends the ``orchestration_run_answered`` signal.

    :param run_id: The id of the run.
    :param answer: The user's answer.
    :raises RunNotWaitingError: If the run is not waiting for an answer.
    """
    # pylint: disable=import-outside-toplevel
    from .tasks.queue import queue_continue_orchestration_run

    with transaction.atomic():
        runs = OrchestrationRun.objects.select_for_update()
        run = runs.filter(pk=run_id, status=OrchestrationRunStatus.WAITING).first()
        if run is None:
            raise RunNotWaitingError()
        run.status = OrchestrationRunStatus.RUNNING
        run.question = ""
        run.save(update_fields=["status", "question", "updated_at"])
        queue_continue_orchestration_run(run_id, answer)
    orchestration_run_answered.send(sender=answer_run, run=run)


def cancel_run(run_id: int) -> bool:
    """
    Cancel a run.

    No further steps are started, and the answer of any step in progress is discarded. Sends the
    ``orchestration_run_finished`` signal.

    :param run_id: The id of the run.
    :returns: True if the run was cancelled, or False if it had already ended or does not exist.
    """
    with transaction.atomic():
        run = OrchestrationRun.objects.select_for_update().filter(pk=run_id, status__in=UNFINISHED).first()
        if run is None:
            return False
        if run.plan is not None:
            plan = plan_of(run)
            plan.cancel()
            run.plan = plan.model_dump(mode="json")
        run.status = OrchestrationRunStatus.CANCELLED
        run.question = ""
        run.completed_at = timezone.now()
        run.save()
    orchestration_run_finished.send(sender=cancel_run, run=run)
    return True


def step_question(
    run: OrchestrationRun, plan: OrchestrationPlan, step: OrchestrationPlanStep, instructions: Optional[str]
) -> str:
    """
    Compose the message that a step sends to its assistant.

    :param run: The run.
    :param plan: The run's plan.
    :param step: The step.
    :param instructions: The ``config.instructions`` of the assistant's harness, if any.
    :returns: The run's objective, the answers of the steps on which this one depends, the instructions, and the
        planner's request.
    """
    # pylint: disable=import-outside-toplevel
    from .runtime import StepOutput, step_message

    earlier = []
    for other in plan.steps:
        if other.key in step.after:
            earlier.append(StepOutput(harness_name=other.llmclient, text=other.answer, failed=False))
    return f"{step_message(run.objective, earlier, instructions)}\n\n{step.message}"


def finish_step(run_id: int, key: str, answer: str, failed: bool) -> None:
    """
    Record the outcome of a step, unless the run is no longer in progress.

    :param run_id: The id of the run.
    :param key: The step's key.
    :param answer: The assistant's answer, or the reason for the failure.
    :param failed: Whether the step failed.
    """
    with transaction.atomic():
        run = locked_run(run_id)
        if run is None:
            return
        plan = plan_of(run)
        step = plan.step(key)
        if step is None:
            return
        step.status = PlanStepStatus.FAILED if failed else PlanStepStatus.SUCCEEDED
        step.answer = answer
        step.ended_at = timezone.now()
        save_plan(run, plan)


def news_lines(run: OrchestrationRun, plan: OrchestrationPlan, answer: str) -> list[str]:
    """
    Compose the message for the planner's next turn, and mark the outcomes that it contains as reported.

    The steps are marked only in ``plan``, which the caller must save.

    :param run: The run.
    :param plan: The run's plan, which is modified.
    :param answer: The user's answer to the planner's question, or an empty string.
    :returns: The paragraphs of the message: the user's answer, the outcomes of finished steps, any steps that are
        blocked by a failure, and the response format.
    """
    lines = []
    if answer:
        lines.append(f"The person answered:\n{answer}")
    for step in plan.news():
        label = f"Step {step.key}, {step.title}: {step.llmclient}"
        if step.status == PlanStepStatus.FAILED:
            lines.append(f"{label} could not answer: {step.answer}")
        else:
            lines.append(f"{label} answered:\n{step.answer}")
        step.is_reported = True
    blocked = plan.with_status(PlanStepStatus.PLANNED)
    if blocked:
        keys = ", ".join(step.key for step in blocked)
        lines.append(
            f"These steps can't start, because one that they build on failed: {keys}. Plan again without them."
        )
    lines.append(protocol(run))
    return lines


__all__ = [
    "RunNotWaitingError",
    "UNFINISHED",
    "adopt_plan",
    "answer_run",
    "ask_person",
    "cancel_run",
    "finish_step",
    "locked_run",
    "news_lines",
    "plan_of",
    "protocol",
    "save_plan",
    "start_steps",
    "step_question",
]
