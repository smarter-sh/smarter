"""
Celery tasks of the API app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.api.tasks.repositories`: the Apply page's batch apply of a GitHub repository.
- :mod:`~smarter.apps.backoffice.api.tasks.queue`: the ``queue_*`` functions, the one place that queues the app's
  tasks (ADR-030, rule 10).

Each task is named ``smarter.apps.api.tasks.<function>`` (:data:`~smarter.apps.backoffice.api.const.TASK_NAME_PREFIX`).
This package exports the ``queue_*`` functions, and no task: a test imports a task from its own module.
"""

# Celery registers a task when its module is imported. queue imports the module of the task that it queues.
from .queue import queue_apply_repository

__all__ = ["queue_apply_repository"]
