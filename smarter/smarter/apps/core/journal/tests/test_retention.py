"""Test :mod:`smarter.apps.core.journal.retention`: how long the journal keeps entries, and their requests' charges."""

from datetime import datetime, timezone
from decimal import Decimal
from http import HTTPStatus
from typing import Optional
from unittest.mock import Mock, patch
from uuid import uuid4

from smarter.apps.core.account.models import Charge, ChargeTypes
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.retention import (
    JournalPruneResult,
    prune_journal,
    retention_cutoff,
)

from .base_classes import TestJournalQueuedTasksMixin

RETENTION = "smarter.apps.core.journal.retention"

# The rows are dated long before any real one, so that pruning in a shared test database deletes only them.
NOW = datetime(2001, 1, 15, tzinfo=timezone.utc)
CUTOFF = datetime(2000, 1, 15, tzinfo=timezone.utc)
EXPIRED = datetime(1999, 12, 1, tzinfo=timezone.utc)
KEPT = datetime(2000, 2, 1, tzinfo=timezone.utc)


def retention_months(months: int) -> Mock:
    """Return a stand-in for ``smarter_settings`` with the given journal retention."""
    settings = Mock(platform_journal_retention_months=months)
    return settings


class TestJournalRetention(TestJournalQueuedTasksMixin):
    """
    Test which journal entries and charges are deleted once they are older than the journal's retention.

    A charge with a journal key is deleted with the entries of its age; an unjournaled charge is kept. :meth:`setUp`
    patches the retention to twelve months, and :meth:`entry` and :meth:`charge` create rows with a given time, which
    are deleted after the test.
    """

    def setUp(self):
        super().setUp()
        patcher = patch(f"{RETENTION}.smarter_settings", retention_months(12))
        patcher.start()
        self.addCleanup(patcher.stop)
        # a locator that no real resource has, so that no budget evaluates these charges.
        self.locator = f"userprofile-test-{uuid4().hex}"

    def entry(self, created_at: datetime) -> SAMJournal:
        """A journal entry created at the given time, which is deleted after the test."""
        entry = SAMJournal.objects.create_entry(
            key=new_journal_key(),
            created_at=created_at,
            thing="LLMClient",
            command="prompt",
            status_code=HTTPStatus.OK,
            request={},
            response={},
        )
        self.addCleanup(SAMJournal.objects.filter(key=entry.key).delete)
        return entry

    def charge(self, created_at: datetime, journal_key: Optional[str]) -> Charge:
        """A charge created at the given time, with or without a journal key, which is deleted after the test."""
        charge = Charge.objects.create(
            resource_locator=self.locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=10,
            completion_tokens=20,
            total_tokens=30,
            total_cost=Decimal("0.01"),
            journal_key=journal_key,
        )
        self.addCleanup(Charge.objects.filter(pk=charge.pk).delete)
        # created_at is set on save, so it's moved to the time the test needs afterwards.
        Charge.objects.filter(pk=charge.pk).update(created_at=created_at)
        return charge

    def test_retention_cutoff(self):
        """The cutoff is the retention's months before the given time."""
        self.assertEqual(retention_cutoff(NOW), CUTOFF)

    def test_retention_cutoff_uses_the_setting(self):
        """The cutoff counts back platform_journal_retention_months."""
        with patch(f"{RETENTION}.smarter_settings", retention_months(3)):
            cutoff = retention_cutoff(NOW)
        self.assertEqual(cutoff, datetime(2000, 10, 15, tzinfo=timezone.utc))

    def test_retention_cutoff_counts_back_from_now(self):
        """Without a time, the cutoff counts back from now."""
        with patch(f"{RETENTION}.timezone.now", return_value=NOW):
            cutoff = retention_cutoff()
        self.assertEqual(cutoff, CUTOFF)

    def test_prune_journal(self):
        """Expired entries and their journaled charges are deleted; newer ones, and unjournaled charges, are kept."""
        expired_entry = self.entry(EXPIRED)
        kept_entry = self.entry(KEPT)
        expired_charge = self.charge(EXPIRED, expired_entry.key)
        kept_charge = self.charge(KEPT, kept_entry.key)
        unjournaled_charge = self.charge(EXPIRED, None)

        result = prune_journal(NOW)

        self.assertIsInstance(result, JournalPruneResult)
        self.assertEqual(result.cutoff, CUTOFF)
        self.assertGreaterEqual(result.entries, 1)
        self.assertGreaterEqual(result.charges, 1)
        self.assertFalse(SAMJournal.objects.filter(key=expired_entry.key).exists())
        self.assertTrue(SAMJournal.objects.filter(key=kept_entry.key).exists())
        self.assertFalse(Charge.objects.filter(pk=expired_charge.pk).exists())
        self.assertTrue(Charge.objects.filter(pk=kept_charge.pk).exists())
        self.assertTrue(Charge.objects.filter(pk=unjournaled_charge.pk).exists())

    def test_prune_journal_with_a_shorter_retention(self):
        """A shorter retention deletes the entries and charges that a longer one keeps."""
        entry = self.entry(KEPT)
        charge = self.charge(KEPT, entry.key)
        with patch(f"{RETENTION}.smarter_settings", retention_months(1)):
            result = prune_journal(datetime(2000, 4, 1, tzinfo=timezone.utc))
        self.assertEqual(result.cutoff, datetime(2000, 3, 1, tzinfo=timezone.utc))
        self.assertFalse(SAMJournal.objects.filter(key=entry.key).exists())
        self.assertFalse(Charge.objects.filter(pk=charge.pk).exists())

    def test_prune_journal_with_nothing_to_delete(self):
        """Pruning before any row's time deletes nothing."""
        entry = self.entry(KEPT)
        result = prune_journal(datetime(1990, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(result.entries, 0)
        self.assertEqual(result.charges, 0)
        self.assertTrue(SAMJournal.objects.filter(key=entry.key).exists())
