"""Test :mod:`smarter.apps.core.journal.tasks.retention`, the Celery Beat task that prunes the journal."""

from datetime import datetime, timezone
from http import HTTPStatus
from unittest.mock import Mock, patch

from smarter.apps.core.journal.const import TASK_NAME_PREFIX
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.tasks.retention import prune_journal_entries

from .base_classes import TestJournalQueuedTasksMixin

RETENTION = "smarter.apps.core.journal.retention"

# Dated long before any real row, so that pruning in a shared test database deletes only this test's rows.
NOW = datetime(2001, 1, 15, tzinfo=timezone.utc)
EXPIRED = datetime(1999, 12, 1, tzinfo=timezone.utc)
KEPT = datetime(2000, 2, 1, tzinfo=timezone.utc)


class TestPruneJournalEntriesTask(TestJournalQueuedTasksMixin):
    """
    Test that the scheduled task deletes the expired journal entries, and returns their number.

    Celery Beat refers to the task by name, so the name must not change. The test patches the retention and the clock,
    and calls the task directly, which runs it in this process.
    """

    def entry(self, created_at: datetime) -> SAMJournal:
        """A journal entry created at the given time, which is deleted after the test."""
        entry = SAMJournal.objects.create_entry(
            key=new_journal_key(),
            created_at=created_at,
            thing="Proxy",
            command="passthrough",
            status_code=HTTPStatus.OK,
            request={},
            response={},
        )
        self.addCleanup(SAMJournal.objects.filter(key=entry.key).delete)
        return entry

    def test_the_task_keeps_its_beat_name(self):
        """Celery Beat sends the task by this name."""
        self.assertEqual(prune_journal_entries.name, f"{TASK_NAME_PREFIX}.prune_journal_entries")

    def test_prune_journal_entries(self):
        """The task deletes the expired entry, keeps the newer one, and returns the number deleted."""
        expired = self.entry(EXPIRED)
        kept = self.entry(KEPT)
        settings = Mock(platform_journal_retention_months=12)
        with (
            patch(f"{RETENTION}.smarter_settings", settings),
            patch(f"{RETENTION}.timezone.now", return_value=NOW),
        ):
            deleted = prune_journal_entries()
        self.assertGreaterEqual(deleted, 1)
        self.assertFalse(SAMJournal.objects.filter(key=expired.key).exists())
        self.assertTrue(SAMJournal.objects.filter(key=kept.key).exists())
