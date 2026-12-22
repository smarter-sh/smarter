"""
Celery tasks of the interview app, and how everything else queues them.

- :mod:`~smarter.apps.frontoffice.interview.tasks.sessions`: save the Interview run of a chat session.
- :mod:`~smarter.apps.frontoffice.interview.tasks.queue`: the ``queue_*`` functions, the one place that queues these
  tasks (ADR-030, rule 10, issue #1098).

The package exports the ``queue_*`` functions, never a task. Importing ``queue`` imports the task module, so that
Celery registers its tasks. Each task names itself ``smarter.apps.interview.tasks.<function>``
(:data:`~smarter.apps.frontoffice.interview.const.TASK_NAME_PREFIX`). A run's questions and answers are the prompt
app's rows, which its own tasks save: see :mod:`smarter.apps.backoffice.prompt.tasks.content_choices`.
"""

from .queue import queue_save_interview_session

__all__ = ["queue_save_interview_session"]
