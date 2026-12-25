"""
The Celery tasks that execute an Orchestrator's run (ADR-037).

They are queued by the functions of :mod:`smarter.apps.backoffice.orchestrator.tasks.queue`, or sent by Beat, never with
``.delay()`` (ADR-030, rule 10).
"""

from smarter.apps.backoffice.orchestrator.const import TASK_NAME_PREFIX
from smarter.common.conf import smarter_settings
from smarter.workers.celery import app


@app.task(
    name=f"{TASK_NAME_PREFIX}.execute_orchestration_run",
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def execute_orchestration_run(run_id: int) -> None:
    """
    Execute an Orchestrator's run, one step at a time (ADR-037).

    It is never retried: each step calls an LLM, and is charged, so a retry would repeat them. A run that fails
    records why, and a run that isn't pending, e.g. one that a retry or a duplicate message delivers again, is left
    as it is.

    :param run_id: The ``OrchestrationRun``'s id.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.orchestrator.runtime import execute_run

    execute_run(run_id)


@app.task(
    name=f"{TASK_NAME_PREFIX}.continue_orchestration_run",
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def continue_orchestration_run(run_id: int, answer: str = "") -> None:
    """
    Take the next turn of a supervisor's planner.

    It is never retried, as :func:`execute_orchestration_run` isn't.

    :param run_id: The ``OrchestrationRun``'s id.
    :param answer: What the person answered to the planner's question, or empty.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.orchestrator.runtime import continue_run

    continue_run(run_id, answer)


@app.task(
    name=f"{TASK_NAME_PREFIX}.carry_out_plan_step",
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def carry_out_plan_step(run_id: int, key: str) -> None:
    """
    Carry out one step of a supervisor's plan.

    It is never retried, as :func:`execute_orchestration_run` isn't.

    :param run_id: The ``OrchestrationRun``'s id.
    :param key: The step's key in the plan.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.orchestrator import runtime

    runtime.carry_out_plan_step(run_id, key)


@app.task(
    name=f"{TASK_NAME_PREFIX}.fail_lost_orchestration_runs",
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def fail_lost_orchestration_runs() -> list[int]:
    """
    Give up the runs whose worker is gone.

    Celery Beat sends it.

    :returns: The runs' ids.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.orchestrator.runtime import fail_lost_runs

    return fail_lost_runs()


__all__ = [
    "carry_out_plan_step",
    "continue_orchestration_run",
    "execute_orchestration_run",
    "fail_lost_orchestration_runs",
]
