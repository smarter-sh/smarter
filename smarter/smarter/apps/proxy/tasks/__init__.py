"""
Celery tasks of the proxy app, and how everything else queues them.

- :mod:`~smarter.apps.proxy.tasks.custom_host`: serve a Proxy on its custom host, and stop serving it there.
- :mod:`~smarter.apps.proxy.tasks.reports.usage`: record a request that a Proxy forwards, refuses or cannot forward, for
  its usage reports.
- :mod:`~smarter.apps.proxy.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks (ADR-030,
  rule 10, issue #1098).

The package exports the ``queue_*`` functions, never a task. Each task names itself
``smarter.apps.proxy.tasks.<function>`` (:data:`~smarter.apps.proxy.const.TASK_NAME_PREFIX`).
"""

from .queue import (
    queue_delete_custom_host,
    queue_deploy_custom_host,
    queue_record_proxy_request,
)

__all__ = ["queue_delete_custom_host", "queue_deploy_custom_host", "queue_record_proxy_request"]
