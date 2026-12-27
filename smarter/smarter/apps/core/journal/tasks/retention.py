"""
The Celery task that deletes journal entries when they are older than the platform's retention.

Audit records are kept for a limited time, 12 months by default. Celery Beat sends :func:`prune_journal_entries` once a
day, and the task deletes the entries that have expired, with the charges of their requests.
:mod:`smarter.apps.core.journal.retention` contains the rules and does the work.

Beat's schedule (:mod:`smarter.workers.celerybeat`) refers to the task by its name,
``smarter.lib.journal.tasks.prune_journal_entries``, so the name must not change. No other code queues it.
"""

from smarter.apps.core.journal.const import TASK_NAME_PREFIX
from smarter.apps.core.journal.retention import prune_journal
from smarter.common.conf import smarter_settings
from smarter.workers.celery import app


@app.task(
    name=f"{TASK_NAME_PREFIX}.prune_journal_entries", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def prune_journal_entries() -> int:
    """
    Celery task: delete the journal entries that are older than the retention, and the charges of their requests.

    Celery Beat sends it once a day. ``smarter_settings.platform_journal_retention_months`` is the retention.

    :returns: The number of journal entries that were deleted.
    """
    result = prune_journal()
    return result.entries


__all__ = ["prune_journal_entries"]
