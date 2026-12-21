"""
Celery tasks of the prompt app, and how everything else queues them.

- :mod:`~smarter.apps.prompt.tasks.history`: record a prompt's history, its tool calls and plugin uses, and purge the
  old history.
- :mod:`~smarter.apps.prompt.tasks.profiles`: delete the visitors' profiles whose retention period has ended.
- :mod:`~smarter.apps.prompt.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098). Celery Beat sends the scheduled ones by their names.

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its tasks. Each task names itself ``smarter.apps.prompt.tasks.<function>``
(:data:`~smarter.apps.prompt.const.TASK_NAME_PREFIX`). Anything else, e.g. a task that a receiver runs at once, or a
test, is imported from its own module.
"""

# Celery Beat sends its task, by its name: imported so that Celery registers it.
from . import profiles  # noqa: F401
from .queue import (
    queue_create_prompt_history,
    queue_create_prompt_plugin_usage,
    queue_create_prompt_tool_call_history,
)

__all__ = [
    "queue_create_prompt_history",
    "queue_create_prompt_plugin_usage",
    "queue_create_prompt_tool_call_history",
]
