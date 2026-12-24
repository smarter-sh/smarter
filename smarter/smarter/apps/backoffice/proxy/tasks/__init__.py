"""
Celery tasks of the proxy app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.proxy.tasks.custom_host`: serve a Proxy on its custom host, and stop serving it there.
- :mod:`~smarter.apps.backoffice.proxy.tasks.reports.month_end`: email the month-end usage report to its distribution lists, on
  the 1st of each month. Only Celery Beat sends it.
- :mod:`~smarter.apps.backoffice.proxy.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks (ADR-030,
  rule 10, issue #1098).

The package exports the ``queue_*`` functions, never a task. Each task names itself
``smarter.apps.backoffice.proxy.tasks.<function>`` (:data:`~smarter.apps.backoffice.proxy.const.TASK_NAME_PREFIX`).
"""

from .queue import queue_delete_custom_host, queue_deploy_custom_host

# Celery registers a task when its module is imported. queue imports the modules of the tasks that are queued; the
# module of the task that only Celery Beat sends is imported here.
from .reports import month_end  # noqa: F401

__all__ = ["queue_delete_custom_host", "queue_deploy_custom_host"]
