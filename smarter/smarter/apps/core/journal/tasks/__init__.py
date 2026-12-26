"""
The Celery tasks of the Smarter Journal, which save its entries and delete the old ones, and how they are queued.

A user shouldn't wait while the platform writes its records. A worker therefore saves each journal entry after the
response has been sent, and deletes expired entries once a day.

- :mod:`~smarter.apps.core.journal.tasks.entries` contains the task that saves an entry, and
  :class:`~smarter.apps.core.journal.tasks.entries.SAMJournalEntryRecord`, the form in which an entry is queued.
- :mod:`~smarter.apps.core.journal.tasks.retention` contains the task that deletes expired entries and their charges.
  Celery Beat sends it.
- :mod:`~smarter.apps.core.journal.tasks.queue` contains
  :func:`~smarter.apps.core.journal.tasks.queue.queue_journal_entry`, the only way to queue an entry (ADR-030, rule 10,
  issue #1098).

**Rules**

- The package exports only ``queue_journal_entry``, and never a task. Import everything else from its module.
- Celery registers a task when its module is imported. Importing the package imports both modules, so a worker knows
  both tasks.
- The tasks are named ``smarter.lib.journal.tasks.<function>``
  (:data:`~smarter.apps.core.journal.const.TASK_NAME_PREFIX`). The schedule of Celery Beat uses these names, so they
  must not change.
"""

# Celery registers a task when its module is imported. queue imports the module of the task that is queued; the
# module of the task that only Celery Beat sends is imported here.
from . import retention  # noqa: F401
from .queue import queue_journal_entry

__all__ = ["queue_journal_entry"]
