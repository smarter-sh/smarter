"""
Celery tasks of the orchestrator app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.orchestrator.tasks.execute`: execute an Orchestrator's run, and carry out
  each step of a supervisor's plan.
- :mod:`~smarter.apps.backoffice.orchestrator.tasks.report`: have the conversation that started a run tell its person how
  it went, or what it asks.
- :mod:`~smarter.apps.backoffice.orchestrator.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098).

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its task, which names itself ``smarter.apps.orchestrator.tasks.<function>``
(:data:`~smarter.apps.backoffice.orchestrator.const.TASK_NAME_PREFIX`), the name it had when it was defined in this module.
"""

from .queue import (
    queue_carry_out_plan_step,
    queue_continue_orchestration_run,
    queue_execute_orchestration_run,
    queue_report_orchestration_run,
)

__all__ = [
    "queue_carry_out_plan_step",
    "queue_continue_orchestration_run",
    "queue_execute_orchestration_run",
    "queue_report_orchestration_run",
]
