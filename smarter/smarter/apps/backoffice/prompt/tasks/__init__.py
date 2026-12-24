"""
Celery tasks of the prompt app, and how everything else queues them.

- :mod:`~smarter.apps.backoffice.prompt.tasks.history`: save each message of a chat session's thread, record its tool calls and plugin
  uses, and purge the old history.
- :mod:`~smarter.apps.backoffice.prompt.tasks.content_choices`: save the questions asked in chat sessions, and the
  people's answers.
- :mod:`~smarter.apps.backoffice.prompt.tasks.attachments`: prepare a file that a person attached to a message.
- :mod:`~smarter.apps.backoffice.prompt.tasks.media`: record the file of an image or a recording that the LLM made,
  and delete it with its row.
- :mod:`~smarter.apps.backoffice.prompt.tasks.queue`: the ``queue_*`` functions, the one place that queues these tasks
  (ADR-030, rule 10, issue #1098). Celery Beat sends the scheduled ones by their names.

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its tasks. Each task names itself ``smarter.apps.prompt.tasks.<function>``
(:data:`~smarter.apps.backoffice.prompt.const.TASK_NAME_PREFIX`). Anything else, e.g. a task that a receiver runs at once, or a
test, is imported from its own module.
"""

from .queue import (
    queue_create_prompt_plugin_usage,
    queue_create_prompt_tool_call_history,
    queue_delete_prompt_media_object,
    queue_prepare_prompt_attachment,
    queue_save_content_choice,
    queue_save_content_choice_answer,
    queue_save_prompt_media,
    queue_save_prompt_message,
)

__all__ = [
    "queue_create_prompt_plugin_usage",
    "queue_create_prompt_tool_call_history",
    "queue_delete_prompt_media_object",
    "queue_prepare_prompt_attachment",
    "queue_save_content_choice",
    "queue_save_content_choice_answer",
    "queue_save_prompt_media",
    "queue_save_prompt_message",
]
