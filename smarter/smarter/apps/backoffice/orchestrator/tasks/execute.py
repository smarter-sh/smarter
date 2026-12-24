"""
The Celery task that executes an Orchestrator's run (ADR-037).

It is queued by :func:`smarter.apps.backoffice.orchestrator.tasks.queue.queue_execute_orchestration_run`, never with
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


__all__ = ["execute_orchestration_run"]
