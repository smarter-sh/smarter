"""
Celery tasks of the visitor app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.visitor.tasks.profiles`: count a visitor's profile after each of their votes, and delete the
  profiles whose retention period has ended.
- :mod:`~smarter.apps.backoffice.visitor.tasks.memories`: save and delete the facts that an LLMClient remembers about a
  visitor, for the LLM's memory tools.
- :mod:`~smarter.apps.backoffice.visitor.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098). Celery Beat sends the scheduled one by its name.

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its tasks. Each task names itself ``smarter.apps.visitor.tasks.<function>``
(:data:`~smarter.apps.backoffice.visitor.const.TASK_NAME_PREFIX`).
"""

from .queue import (
    queue_count_visitor_profile,
    queue_delete_visitor_memory,
    queue_save_visitor_memory,
)

__all__ = ["queue_count_visitor_profile", "queue_delete_visitor_memory", "queue_save_visitor_memory"]
