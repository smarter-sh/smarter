"""
Celery tasks of the account app, and the functions that queue them.

Recording charges and exporting a user's data take too long, or happen too often, to do during a request. This package
runs them in a worker.

- :mod:`~smarter.apps.core.account.tasks.billing`: records charges, aggregates them, and enforces budgets.
- :mod:`~smarter.apps.core.account.tasks.contacts`: invites account contacts to the Slack workspace.
- :mod:`~smarter.apps.core.account.tasks.data_exports`: creates users' data exports, and deletes expired ones.
- :mod:`~smarter.apps.core.account.tasks.queue`: the ``queue_*`` functions, which are the only way to queue these tasks
  (ADR-030, rule 10, issue #1098).

**Rules**

- Other code calls the ``queue_*`` functions, so the package exports those and not the tasks. A test, or code that runs
  a task synchronously, imports the task from its own module.
- Celery Beat sends the scheduled tasks by name. Every name has the form ``smarter.apps.account.tasks.<function>``
  (:data:`~smarter.apps.core.account.const.TASK_NAME_PREFIX`), whatever module the task is in, so moving a task doesn't
  break a schedule.
"""

# Celery registers a task when its module is imported. queue imports the modules of the tasks that are queued; the
# module whose tasks only Celery Beat sends is imported here.
from . import contacts  # noqa: F401
from .queue import queue_create_charge, queue_create_data_export

__all__ = ["queue_create_charge", "queue_create_data_export"]
