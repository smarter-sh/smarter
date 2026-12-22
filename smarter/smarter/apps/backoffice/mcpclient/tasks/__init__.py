"""
Celery tasks of the mcpclient app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.mcpclient.tasks.refresh`: refresh one MCPClient's catalog, or every active one's.
- :mod:`~smarter.apps.backoffice.mcpclient.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098). Celery Beat sends ``refresh_mcpclients`` by its name.

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its tasks. Each task names itself ``smarter.apps.mcpclient.tasks.<function>``
(:data:`~smarter.apps.backoffice.mcpclient.const.TASK_NAME_PREFIX`), the name it had when the tasks were this module. Anything
else, e.g. a task that a test runs, is imported from its own module.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with Lawrence
    McDaniel as co-author. It is experimental, and will be documented.
"""

from .queue import queue_refresh_mcpclient

__all__ = ["queue_refresh_mcpclient"]
