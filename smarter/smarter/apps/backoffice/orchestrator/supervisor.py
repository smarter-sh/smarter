"""
Run the ``supervisor`` strategy: a planner writes a plan, assistants carry it out, and the planner reads what they answered.

Each step of the plan is a Celery task of its own, so steps that don't wait for each other run together, up to
:data:`~smarter.apps.backoffice.orchestrator.const.MAX_STEPS_AT_ONCE`, and a run between two of them holds no worker:

.. code-block:: text

    take_turn()        the planner answers: a plan, a question, or the result
      start_steps()      queue the steps that wait for no other
        carry_out_step()   ask one assistant, keep its answer, then start_steps() again
      continue_run()     nothing is left to start: tell the planner what became of the steps, and take_turn()

A run that asks the person who started it a question is ``waiting``, until :func:`answer_run` continues it. Every change of
a run's plan or status is made while its row is locked, because several workers carry out one run.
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
    orchestration_run_answered,
    orchestration_run_finished,
    orchestration_run_waiting,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])

UNFINISHED = (OrchestrationRunStatus.PENDING, OrchestrationRunStatus.RUNNING, OrchestrationRunStatus.WAITING)
"""The statuses of a run that hasn't ended."""

PROTOCOL = (
    'Answer with only JSON. To have work done: {"plan": [{"key": "1", "title": "<what the assistant is doing, in a few words, e.g. Writing the tests>", '
    '"assistant": "<the assistant\'s name>", "message": "<what to ask it>", "after": ["<the key of a step that it builds '
    'on>"]}]}. Steps that wait for no other run at the same time, and each is given the answers of the steps that it '
    "builds on. You are told when all of them have ended. A new plan replaces the steps that haven't started. To ask one "
    'assistant one thing: {"next": "<the assistant\'s name>", "message": "<what to ask it>"}. When the objective is '
    'achieved, or can\'t be: {"done": true, "result": "<the final answer>"}.'
)
"""How a supervisor's planner answers, which every message to it repeats."""

QUESTION_PROTOCOL = (
    'When you can\'t go on without the person who started this: {"question": "<what to ask them>"}. Ask only what nobody '
    "else can answer."
)
"""What the planner is told besides, in a run that a conversation started, whose person can answer."""


class RunNotWaitingError(Exception):
    """An answer for a run that asks nothing."""


def protocol(run: OrchestrationRun) -> str:
    """
    Return how the planner answers.

    :param run: The run.
    :returns: The protocol, with questions only if somebody can answer them.
    """
    if run.prompt_id is None:  # type: ignore[attr-defined]
        return PROTOCOL
    return f"{PROTOCOL} {QUESTION_PROTOCOL}"


def plan_of(run: OrchestrationRun) -> OrchestrationPlan:
    """
    Return a run's plan.

    :param run: The run.
    :returns: The plan, empty until the planner writes it.
    """
    return OrchestrationPlan.model_validate(run.plan or {})


def save_plan(run: OrchestrationRun, plan: OrchestrationPlan) -> None:
    """
    Save a run's plan.

    The caller holds the lock of the run's row.

    :param run: The run.
    :param plan: The plan.
    """
    run.plan = plan.model_dump(mode="json")
    run.save(update_fields=["plan", "updated_at"])


def locked_run(run_id: int) -> Optional[OrchestrationRun]:
    """
    Lock a run that is under way.

    The caller is in a transaction.

    :param run_id: The run's id.
    :returns: The run, or None if it has ended, waits, or was deleted.
    """
    runs = OrchestrationRun.objects.select_for_update().filter(pk=run_id, status=OrchestrationRunStatus.RUNNING)
    return runs.first()


def planned_step(entry: object) -> OrchestrationPlanStep:
    """
    Read one step of a plan, as the planner wrote it.

    :param entry: The step's JSON.
    :returns: The step.
    :raises PlanProblemError: If it isn't one.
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
    Read the steps of the planner's decision: a whole plan, or the one assistant to ask next.

    :param run: The run.
    :param plan: Its plan so far.
    :param decision: The decision.
    :returns: The steps.
    :raises PlanProblemError: If it has none.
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
    Make the planner's decision the run's plan.

    :param run_id: The run's id.
    :param decision: The decision.
    :param llmclients: The names of the assistants that may be asked.
    :raises PlanProblemError: If the plan can't be carried out.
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
    Queue the steps that may start, or the planner's next turn when nothing runs and nothing can start.

    :param run_id: The run's id.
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
    Stop a run until the person who started it answers.

    :param run_id: The run's id.
    :param question: What the planner asks.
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
    Continue a run that waits, with the person's answer.

    :param run_id: The run's id.
    :param answer: What they answered.
    :raises RunNotWaitingError: If it asks nothing.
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

    No other step starts, and the answer of one that is under way is dropped.

    :param run_id: The run's id.
    :returns: True if this cancelled it, False if it had ended.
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
    Return the message that a step sends to its assistant.

    :param run: The run.
    :param plan: Its plan.
    :param step: The step.
    :param instructions: The assistant's ``config.instructions``, if any.
    :returns: The objective, the answers that the step builds on, the instructions, and what the planner asks.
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
    Keep what became of a step, unless its run has ended meanwhile.

    :param run_id: The run's id.
    :param key: The step's key.
    :param answer: What the assistant answered, or why it failed.
    :param failed: Whether it failed.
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
    Return what the planner is told at its next turn, and mark it as told.

    :param run: The run.
    :param plan: Its plan.
    :param answer: The person's answer to the planner's question, or empty.
    :returns: The message's paragraphs.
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
