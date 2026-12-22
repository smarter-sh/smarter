"""
The Celery task that deletes the journal's unreferenced blobs.

Celery Beat sends it, by its name, ``smarter.apps.core.journal.tasks.prune_journal_blobs``, and nothing queues it. The
``prune_journal_blobs`` management command does the same work, in its own process.
"""

from datetime import timedelta

from smarter.apps.core.journal.const import TASK_NAME_PREFIX
from smarter.apps.core.journal.models import BLOB_PRUNE_GRACE, SAMJournalBlob
from smarter.common.conf import smarter_settings
from smarter.workers.celery import app


@app.task(name=f"{TASK_NAME_PREFIX}.prune_journal_blobs", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def prune_journal_blobs(grace_days: int = BLOB_PRUNE_GRACE.days) -> int:
    """
    Celery task: delete the journal's blobs that no entry references.

    Celery Beat runs it weekly.

    :param grace_days: How many days an unreferenced blob is kept after its last use.
    :returns: The number of blobs deleted.
    """
    grace = timedelta(days=grace_days)
    deleted = SAMJournalBlob.objects.prune(grace=grace)
    return deleted


__all__ = ["prune_journal_blobs"]
