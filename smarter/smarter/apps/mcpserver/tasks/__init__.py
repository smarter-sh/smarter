"""
Celery tasks of the mcpserver app, and how everything else queues them.

- :mod:`~smarter.apps.mcpserver.tasks.indexing`: index a repository, the blog, or all of them.
- :mod:`~smarter.apps.mcpserver.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098). Celery Beat sends ``index_repositories`` by its name.

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its tasks. Each task names itself ``smarter.apps.mcpserver.tasks.<function>``
(:data:`~smarter.apps.mcpserver.const.TASK_NAME_PREFIX`). Anything else, e.g. a task that a test runs, is imported
from its own module.
"""

from .queue import (
    queue_index_blog,
    queue_index_repositories,
    queue_index_repository,
    queue_indexing,
    queue_indexing_key,
)

__all__ = [
    "queue_index_blog",
    "queue_index_repositories",
    "queue_index_repository",
    "queue_indexing",
    "queue_indexing_key",
]
