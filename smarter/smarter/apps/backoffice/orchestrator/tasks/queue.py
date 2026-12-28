"""
The one place that queues the orchestrator app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). So this module is where to look for what
queues a task, and the one place that a test patches so that nothing reaches a real worker, which would call LLMs, and
charge for them.
"""

from typing import Optional

from django.db import transaction

from smarter.apps.backoffice.orchestrator.models import OrchestrationRun, Orchestrator
from smarter.apps.backoffice.orchestrator.runtime import check_may_run
from smarter.apps.backoffice.orchestrator.signals import orchestration_run_queued
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import UserProfile

from .execute import (
    carry_out_plan_step,
    continue_orchestration_run,
    execute_orchestration_run,
)
from .report import report_orchestration_run

REPORT_RETRY_SECONDS = 10
"""How long a report waits before it looks again whether another prompt of its chat still runs."""


def queue_execute_orchestration_run(
    orchestrator: Orchestrator, user_profile: UserProfile, objective: str, prompt: Optional[Prompt] = None
) -> OrchestrationRun:
    """
    Start a run of an Orchestrator: check that it may start, record it, and queue its execution.

    The api's runs view calls it. The task,
    :func:`~smarter.apps.backoffice.orchestrator.tasks.execute.execute_orchestration_run`, is queued once the run's row
    is committed, so that the worker finds it. The ``orchestration_run_queued`` signal is sent.

    .. code-block:: python

        run = queue_execute_orchestration_run(orchestrator, user_profile, "Prepare the board pack for Q4 2025.")

    :param orchestrator: The Orchestrator.
    :param user_profile: The profile of the user who starts it.
    :param objective: What the run is to achieve, e.g. "Prepare the board pack for Q4 2025."
    :param prompt: The conversation that starts it, or None. Its user can then answer the run's questions, and pays for
        it.
    :returns: The run, ``pending``.
    :raises OrchestrationRefusedError: If the run may not start, from
        :func:`~smarter.apps.backoffice.orchestrator.runtime.check_may_run`.
    """
    check_may_run(orchestrator, user_profile.user)
    run = OrchestrationRun.objects.create(
        orchestrator=orchestrator, objective=objective, started_by=user_profile, prompt=prompt
    )
    run_id = run.pk
    transaction.on_commit(lambda: execute_orchestration_run.delay(run_id))
    orchestration_run_queued.send(sender=queue_execute_orchestration_run, run=run)
    return run


def queue_continue_orchestration_run(run_id: int, answer: str = "") -> None:
    """
    Queue the next turn of a run's planner.

    The task is :func:`~smarter.apps.backoffice.orchestrator.tasks.execute.continue_orchestration_run`.

    :param run_id: The run's id.
    :param answer: What the user answered to the planner's question, or an empty string.
    """
    transaction.on_commit(lambda: continue_orchestration_run.delay(run_id, answer))


def queue_carry_out_plan_step(run_id: int, key: str) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.orchestrator.tasks.execute.carry_out_plan_step`, one step of a planner's plan.

    :param run_id: The run's id.
    :param key: The step's key in the plan.
    """
    transaction.on_commit(lambda: carry_out_plan_step.delay(run_id, key))


def queue_report_orchestration_run(run_id: int, status: str, attempt: int = 1) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.orchestrator.tasks.report.report_orchestration_run`.

    :param run_id: The run's id.
    :param status: The run's status.
    :param attempt: 1, or how often the task has looked for its turn.
    """
    countdown = 0 if attempt == 1 else REPORT_RETRY_SECONDS
    transaction.on_commit(
        lambda: report_orchestration_run.apply_async(args=(run_id, status, attempt), countdown=countdown)
    )


__all__ = [
    "queue_carry_out_plan_step",
    "queue_continue_orchestration_run",
    "queue_execute_orchestration_run",
    "queue_report_orchestration_run",
]
