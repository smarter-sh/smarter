"""Test smarter.apps.core.journal.tasks.queue, the one place that queues the Smarter Journal's Celery tasks (#1098)."""

from datetime import datetime, timezone

from django.db import transaction

from smarter.apps.core.journal import tasks
from smarter.apps.core.journal.const import TASK_NAME_PREFIX
from smarter.apps.core.journal.tasks import queue
from smarter.apps.core.journal.tasks.entries import SAMJournalEntryRecord
from smarter.common.utils import hash_factory
from smarter.lib.unittest.queued_tasks import QueueConventionTests, queued_tasks_of

from .base_classes import TestJournalQueuedTasksMixin

PREFIX = f"{TASK_NAME_PREFIX}."

QUEUED_TASKS = {
    "create_journal_entry": f"{PREFIX}create_journal_entry",
}
"""The Celery name of each task that queue.py queues: the names that tasks.py gave them, kept in the package."""


class TestJournalQueue(TestJournalQueuedTasksMixin, QueueConventionTests):
    """
    Test that ``queue.py`` is the only module that queues a journal task, after the transaction commits.

    The checks of the convention come from :class:`~smarter.lib.unittest.queued_tasks.QueueConventionTests`.
    ``prune_journal_entries`` is the exception: Celery Beat sends it. The class also tests that
    :class:`~smarter.apps.core.journal.tests.base_classes.TestJournalQueuedTasksMixin` patches every queued task.
    """

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = QUEUED_TASKS
    not_queued = frozenset({"prune_journal_entries"})

    def test_the_mixin_patches_every_queued_task(self):
        """Each task that queue.py holds is patched, its delay and its apply_async, so a new one can't be missed."""
        self.assertEqual(set(self.journal_tasks), set(QUEUED_TASKS))
        for name, task in queued_tasks_of(queue).items():
            with self.subTest(task=name):
                self.assertIs(task.delay, self.journal_tasks[name].delay)

    def test_the_entry_is_queued_when_the_transaction_commits(self):
        """Inside a transaction, nothing is sent until it commits, so that a rolled back request queues nothing."""
        record = SAMJournalEntryRecord(
            key=hash_factory(length=64),
            created_at=datetime.now(timezone.utc),
            user_id=None,
            thing="Guardrail",
            command="apply",
            status_code=200,
            request={},
            response={},
        )
        delay = self.journal_tasks["create_journal_entry"].delay
        with transaction.atomic():
            queue.queue_journal_entry(record)
            delay.assert_not_called()
        delay.assert_called_once()
        payload = delay.call_args.args[0]
        self.assertEqual(payload["key"], record.key)
