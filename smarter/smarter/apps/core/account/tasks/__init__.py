"""
Celery tasks of the account app, and how everything else queues them.

- :mod:`~smarter.apps.core.account.tasks.billing`: record charges, aggregate them, and enforce budgets.
- :mod:`~smarter.apps.core.account.tasks.contacts`: invite account contacts to the Slack workspace.
- :mod:`~smarter.apps.core.account.tasks.data_exports`: users' data exports, and the deletion of expired ones.
- :mod:`~smarter.apps.core.account.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098). Celery Beat sends the scheduled ones by their names.

Every task is queued through those functions and nothing else, so they, and not the tasks, are what this package
exports. Each task names itself ``smarter.apps.account.tasks.<function>``
(:data:`~smarter.apps.core.account.const.TASK_NAME_PREFIX`), whatever its module. Code that runs a task synchronously,
or a test, imports the task from its own module.
"""

# Celery registers a task when its module is imported. queue imports the modules of the tasks that are queued; the
# module whose tasks only Celery Beat sends is imported here.
from . import contacts  # noqa: F401
from .queue import queue_create_charge, queue_create_data_export

__all__ = ["queue_create_charge", "queue_create_data_export"]
