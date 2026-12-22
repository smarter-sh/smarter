"""
The Celery task that deletes the journal entries older than the retention, and their requests' charges.

Celery Beat sends it, by its name, ``smarter.apps.core.journal.tasks.prune_journal_entries``, and nothing queues it. See
:mod:`smarter.apps.core.journal.retention`.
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
    Celery task: delete the journal entries older than ``platform_journal_retention_months``, and their charges.

    Celery Beat runs it daily.

    :returns: The number of journal entries deleted.
    """
    result = prune_journal()
    return result.entries


__all__ = ["prune_journal_entries"]
