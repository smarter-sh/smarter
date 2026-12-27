"""Test the journal's Celery tasks, :mod:`smarter.apps.core.journal.tasks.entries`, and how they are queued."""

# a bound Celery task is called without its self, which Celery passes: pylint can't tell.
# pylint: disable=no-value-for-parameter

from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from unittest.mock import MagicMock, patch

from django.db import DataError, transaction
from pydantic import ValidationError
from redis.exceptions import TimeoutError as RedisTimeoutError

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.tasks.entries import (
    SAMJournalEntryRecord,
    create_journal_entry,
    write_journal_entry,
)
from smarter.apps.core.journal.tasks.queue import queue_journal_entry
from smarter.common.utils import hash_factory
from smarter.lib.cache.client import reset_breakers
from smarter.lib.celery_conf.publish import broker_breaker

from .base_classes import TestJournalQueuedTasksMixin

ENTRIES = "smarter.apps.core.journal.tasks.entries"
QUEUE = "smarter.apps.core.journal.tasks.queue"


class TestJournalTasks(TestAccountMixin, TestJournalQueuedTasksMixin):
    """
    Test that a queued journal entry is saved exactly once, with the key and time of its response.

    A response queues a record of itself, and the worker saves it. A retry must not save the entry again, a failure is
    signaled only when it won't be retried, and an entry that can't be queued is saved immediately. :meth:`record`
    builds a record, :meth:`delay` returns the stand-in of the task's ``delay``, and :meth:`broker_down` makes it fail
    as it does when the broker is unreachable.
    """

    def record(self) -> SAMJournalEntryRecord:
        """A new entry, which is deleted after the test."""
        record = SAMJournalEntryRecord(
            key=hash_factory(length=64),
            created_at=datetime.now(timezone.utc) - timedelta(seconds=30),
            user_id=self.admin_user.pk,
            thing="Guardrail",
            command="apply",
            status_code=HTTPStatus.CREATED,
            request={"url": "http://localhost:9357/api/v1/cli/apply/"},
            response={"data": {"a": 1}},
            resource_locator="",
            api_key_locator="",
        )
        self.addCleanup(SAMJournal.objects.filter(key=record.key).delete)
        return record

    def test_the_duration(self):
        """The entry has the record's duration.

        One that was queued before there was a duration has none.
        """
        record = self.record().model_copy(update={"duration_ms": 1234})
        self.assertIsNotNone(write_journal_entry(record))
        self.assertEqual(SAMJournal.objects.get(key=record.key).duration_ms, 1234)
        queued = self.record().model_dump(mode="json")
        del queued["duration_ms"]
        older = SAMJournalEntryRecord.model_validate(queued)
        self.assertIsNotNone(write_journal_entry(older))
        self.assertIsNone(SAMJournal.objects.get(key=older.key).duration_ms)

    def delay(self) -> MagicMock:
        """The stand-in for create_journal_entry's delay."""
        return self.journal_tasks["create_journal_entry"].delay

    def broker_down(self) -> None:
        """Make create_journal_entry's delay fail, as it does when the broker can't be reached, for this test."""
        delay = self.delay()
        delay.side_effect = ConnectionError("no broker")
        self.addCleanup(setattr, delay, "side_effect", None)

    def test_write_journal_entry(self):
        """Test that the entry is saved with the record's fields, and the created signal is sent."""
        record = self.record()
        with patch(f"{ENTRIES}.journal_entry_created.send") as created:
            journal = write_journal_entry(record)
        self.assertIsNotNone(journal)
        created.assert_called_once()
        entry = SAMJournal.objects.get(key=record.key)
        self.assertEqual(entry.user, self.admin_user)
        self.assertEqual(entry.created_at, record.created_at)
        self.assertEqual(entry.status_code, HTTPStatus.CREATED)
        self.assertEqual(entry.request, record.request)
        self.assertEqual(entry.response, record.response)

    def test_write_journal_entry_with_locators(self):
        """Test that the resource and the API key that a record names are saved on the entry."""
        record = self.record()
        record.resource_locator = "llmclient-rMTAwMDAwMQx"
        record.api_key_locator = "smarterauthtoken-rMTAwMDAwMgx"
        write_journal_entry(record)
        entry = SAMJournal.objects.get(key=record.key)
        self.assertEqual(entry.resource_locator, "llmclient-rMTAwMDAwMQx")
        self.assertEqual(entry.api_key_locator, "smarterauthtoken-rMTAwMDAwMgx")

    def test_write_journal_entry_without_locators(self):
        """Test that a record that names no resource or API key, e.g. a session's, saves both empty."""
        record = self.record()
        write_journal_entry(record)
        entry = SAMJournal.objects.get(key=record.key)
        self.assertEqual(entry.resource_locator, "")
        self.assertEqual(entry.api_key_locator, "")

    def test_create_journal_entry_with_locators(self):
        """Test that the locators survive the record's trip through JSON, as the worker receives it."""
        record = self.record()
        record.resource_locator = "proxy-rMTAwMDAwMwx"
        record.api_key_locator = "smarterauthtoken-rMTAwMDAwNAx"
        create_journal_entry(record.model_dump(mode="json"))
        entry = SAMJournal.objects.get(key=record.key)
        self.assertEqual(entry.resource_locator, "proxy-rMTAwMDAwMwx")
        self.assertEqual(entry.api_key_locator, "smarterauthtoken-rMTAwMDAwNAx")

    def test_write_journal_entry_is_idempotent(self):
        """Test that a retry of a saved entry does nothing."""
        record = self.record()
        write_journal_entry(record)
        self.assertIsNone(write_journal_entry(record))
        self.assertEqual(SAMJournal.objects.filter(key=record.key).count(), 1)

    def test_create_journal_entry(self):
        """Test that the task saves the entry from the record's JSON."""
        record = self.record()
        create_journal_entry(record.model_dump(mode="json"))
        self.assertTrue(SAMJournal.objects.filter(key=record.key).exists())

    def test_create_journal_entry_not_retryable(self):
        """Test that an error that won't be retried sends journal_entry_failed, and is raised."""
        record = self.record()
        with (
            patch(f"{ENTRIES}.write_journal_entry", side_effect=DataError("too long")),
            patch(f"{ENTRIES}.journal_entry_failed.send") as failed,
        ):
            with self.assertRaises(DataError):
                create_journal_entry(record.model_dump(mode="json"))
        failed.assert_called_once()
        self.assertEqual(failed.call_args.kwargs["user"], self.admin_user.pk)

    def test_create_journal_entry_from_an_invalid_record(self):
        """An invalid record is reported at once, and the logged error doesn't quote the request."""
        queued = self.record().model_dump(mode="json")
        queued["status_code"] = "not a status"
        queued["request"] = {"body": "a private prompt"}
        with patch(f"{ENTRIES}.journal_entry_failed.send") as failed:
            with self.assertRaises(ValidationError) as raised:
                create_journal_entry(queued)
        failed.assert_called_once()
        signal = failed.call_args.kwargs
        self.assertEqual((signal["user"], signal["thing"]), (self.admin_user.pk, "Guardrail"))
        self.assertIsNone(signal["request"])
        self.assertIs(signal["error"], raised.exception)
        self.assertNotIn("not a status", str(raised.exception))
        self.assertNotIn("a private prompt", str(raised.exception))

    def test_create_journal_entry_retryable(self):
        """Test that an error that will be retried doesn't send journal_entry_failed."""
        record = self.record()
        with (
            patch(f"{ENTRIES}.write_journal_entry", side_effect=ValueError("db down")),
            patch(f"{ENTRIES}.journal_entry_failed.send") as failed,
        ):
            with self.assertRaises(ValueError):
                create_journal_entry(record.model_dump(mode="json"))
        failed.assert_not_called()

    def test_queue_journal_entry(self):
        """Test that the entry is queued, and that the worker saves it from the queued JSON."""
        record = self.record()
        queue_journal_entry(record)
        self.delay().assert_called_once()
        payload = self.delay().call_args.args[0]
        self.assertFalse(SAMJournal.objects.filter(key=record.key).exists())
        create_journal_entry(payload)
        entry = SAMJournal.objects.get(key=record.key)
        self.assertEqual(entry.request, record.request)
        self.assertEqual(entry.response, record.response)

    def test_the_record_is_copied_when_queued(self):
        """A change to the response after it is queued doesn't affect the journal."""
        record = self.record()
        with transaction.atomic():
            queue_journal_entry(record)
            record.response["data"]["a"] = 2  # type: ignore[index, call-overload]
        payload = self.delay().call_args.args[0]
        self.assertEqual(payload["response"], {"data": {"a": 1}})

    def test_queue_journal_entry_without_a_broker(self):
        """An entry that can't be queued is saved immediately."""
        record = self.record()
        self.broker_down()
        with self.assertLogs(QUEUE, level="WARNING"):
            queue_journal_entry(record)
        self.assertEqual(SAMJournal.objects.get(key=record.key).response, record.response)

    def test_an_entry_that_is_lost_after_the_commit(self):
        """An entry that can be neither queued nor saved is reported, and the transaction's owner isn't disturbed."""
        record = self.record()
        self.broker_down()
        error = ValueError("no database")
        with (
            patch(f"{QUEUE}.write_journal_entry", side_effect=error),
            patch(f"{ENTRIES}.journal_entry_failed.send") as failed,
        ):
            with transaction.atomic():
                queue_journal_entry(record)
        failed.assert_called_once()
        self.assertIs(failed.call_args.kwargs["error"], error)
        self.assertEqual(failed.call_args.kwargs["user"], self.admin_user.pk)

    def test_an_entry_that_is_lost_without_a_transaction(self):
        """Outside a transaction, the caller learns that the entry was lost, so that it returns no key."""
        record = self.record()
        self.broker_down()
        with patch(f"{QUEUE}.write_journal_entry", side_effect=ValueError("no database")):
            with self.assertRaises(ValueError):
                queue_journal_entry(record)

    def test_queue_journal_entry_while_redis_is_unreachable(self):
        """Test that while the broker's breaker is open, the entry is saved at once, without trying the broker."""
        record = self.record()
        try:
            with self.assertLogs("smarter.lib.cache.client", level="WARNING"):
                broker_breaker().record_failure(RedisTimeoutError("Timeout reading from socket"))
            queue_journal_entry(record)
        finally:
            reset_breakers()
        self.delay().assert_not_called()
        self.assertTrue(SAMJournal.objects.filter(key=record.key).exists())
