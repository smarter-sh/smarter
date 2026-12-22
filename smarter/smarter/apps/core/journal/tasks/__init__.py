"""
Celery tasks of the Smarter Journal, and how everything else queues them.

- :mod:`~smarter.apps.core.journal.tasks.entries`: save a journal entry, and :class:`~smarter.apps.core.journal.tasks.entries.SAMJournalEntryRecord`, which it is queued with.
- :mod:`~smarter.apps.core.journal.tasks.blobs`: delete the blobs that no entry references. Celery Beat runs it.
- :mod:`~smarter.apps.core.journal.tasks.retention`: delete the entries older than the retention, and their charges. Celery
  Beat runs it.
- :mod:`~smarter.apps.core.journal.tasks.queue`: ``queue_journal_entry``, the one place that queues these tasks (ADR-030,
  rule 10, issue #1098).

The package exports the ``queue_*`` functions, never a task. Celery registers each task when it imports the package:
``queue`` imports the entries module, and the blobs and retention modules are imported here for Celery Beat's tasks. Each task names
itself ``smarter.lib.journal.tasks.<function>`` (:data:`~smarter.apps.core.journal.const.TASK_NAME_PREFIX`), which Beat's
schedule uses. Anything else is imported from its own module.
"""

# Celery registers a task when its module is imported. queue imports the module of the task that is queued; the
# module of the task that only Celery Beat sends is imported here.
from . import blobs, retention  # noqa: F401
from .queue import queue_journal_entry

__all__ = ["queue_journal_entry"]
