"""
Queueing: the only way to hand a journal entry to a Celery worker.

An audit log must not lose a record, and must not contain one of something that never happened.
:func:`queue_journal_entry` takes care of both, so that the code that journals a request doesn't have to:

1. It copies the entry, so that a later change to the response doesn't change the record.
2. It waits until the current database transaction commits. If the transaction is rolled back, the entry is discarded.
3. :func:`send_journal_entry` then queues :func:`~smarter.apps.core.journal.tasks.entries.create_journal_entry`. If
   Redis, Celery's broker, can't be reached, it saves the entry immediately instead.
4. If that fails too, the gap in the journal is logged. The transaction has succeeded by then, and so has the request
   that the entry describes, so the error doesn't reach the code that commits.

All code queues the task with this module, and never with the task's own ``delay()`` or ``apply_async()`` (ADR-030, rule
10, issue #1098). It is therefore the one place that a test has to patch to keep entries from reaching a real worker, as
:class:`~smarter.apps.core.journal.tests.base_classes.TestJournalQueuedTasksMixin` does.

``prune_journal_entries``, the journal's other task, isn't here, because only Celery Beat sends it.
"""

from functools import partial

from django.db import transaction

from smarter.lib import logging
from smarter.lib.celery_conf.publish import delay_through_breaker
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .entries import (
    SAMJournalEntryRecord,
    create_journal_entry,
    report_lost_entry,
    write_journal_entry,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])
error_logger = logging.getSmarterLogger(__name__)
"""Logs whatever the waffle switches, for a journal entry that could not be queued."""


def queue_journal_entry(record: SAMJournalEntryRecord) -> None:
    """
    Queue a journal entry, to be saved by a Celery worker once the current transaction commits.

    Outside a transaction, the entry is sent immediately. A transaction that is rolled back discards it. The entry is
    copied first, so the caller may change the documents afterwards.

    :param record: The entry, with its whole request and response.
    :raises Exception: Outside a transaction, whatever error prevented the entry from being saved, if it could be
        neither queued nor saved. The caller then knows that the entry's key is worthless, and sends
        ``journal_entry_failed``. Inside a transaction, :func:`send_committed_journal_entry` does so instead.
    """
    # the documents are copied now, as the client received them: nothing that changes them after the
    # response is built reaches the journal.
    snapshot = record.model_copy(deep=True)
    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(partial(send_committed_journal_entry, snapshot))
    else:
        send_journal_entry(snapshot)


def send_committed_journal_entry(record: SAMJournalEntryRecord) -> None:
    """
    Queue or save a journal entry after its transaction has committed, and never raise an error.

    Django calls it inside the ``commit()`` of whoever opened the transaction, whose work is done. An entry that can be
    neither queued nor saved is reported with ``journal_entry_failed``.

    :param record: The entry, with its whole request and response.
    """
    try:
        send_journal_entry(record)
    except Exception as e:  # pylint: disable=broad-exception-caught
        report_lost_entry(record, e)


def send_journal_entry(record: SAMJournalEntryRecord) -> None:
    """
    Queue the task that saves a journal entry, or save the entry now if the task can't be queued.

    :func:`queue_journal_entry` calls it, once any transaction has committed. If Celery's broker is down, the response is
    slower, but the journal has no gap.

    The task is sent through the broker's circuit breaker
    (:func:`smarter.lib.celery_conf.publish.delay_through_breaker`). While Redis can't be reached, the first request
    waits for the broker's timeout, and the ones after it save their entry without waiting (issue #1096).

    :param record: The entry, with its whole request and response.
    :raises Exception: Whatever error prevented the entry from being saved, if it could be neither queued nor saved.
    """
    payload = record.model_dump(mode="json")
    try:
        delay_through_breaker(create_journal_entry, payload)
    except Exception as e:  # pylint: disable=broad-exception-caught
        error_logger.warning(
            "could not queue journal entry %s, and is saving it now: %s",
            record.key,
            type(e).__name__,
        )
        write_journal_entry(record)
        return
    logger.debug("queued journal entry %s", record.key)


__all__ = ["queue_journal_entry"]
