"""
The one place that queues the Smarter Journal's Celery tasks.

Every task of the journal is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). So this module is where to look for what
queues a task, and the one place that a test patches so that nothing reaches a real worker.
"""

from functools import partial

from django.db import transaction

from smarter.lib import logging
from smarter.lib.celery_conf.publish import delay_through_breaker
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .entries import (
    SAMJournalEntryRecord,
    create_journal_entry,
    write_journal_entry,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])
error_logger = logging.getSmarterLogger(__name__)
"""Logs whatever the waffle switches, for a journal entry that could not be queued."""


def queue_journal_entry(record: SAMJournalEntryRecord) -> None:
    """
    Queue a journal entry, to be saved by a Celery worker.

    The entry is sent once the current transaction commits (at once, outside a transaction), by
    :func:`send_journal_entry`. A rolled back transaction queues nothing.

    :param record: The entry, with its whole request and response.
    :raises Exception: Whatever saving the entry raised, if it couldn't be queued nor saved.
    """
    # the documents are copied now, as the client received them: nothing that changes them after the
    # response is built reaches the journal.
    snapshot = record.model_copy(deep=True)
    transaction.on_commit(partial(send_journal_entry, snapshot))


def send_journal_entry(record: SAMJournalEntryRecord) -> None:
    """
    Send :func:`~smarter.apps.core.journal.tasks.entries.create_journal_entry`, or save the entry now.

    :func:`queue_journal_entry` calls it once the transaction commits. If the task can't be sent, e.g.
    because the broker is down, the entry is saved now instead: the response is slower, but the journal
    has no gap. The task goes through the broker's circuit breaker
    (:func:`smarter.lib.celery_conf.publish.delay_through_breaker`), so while Redis can't be reached,
    only the first request waits for the broker's timeout, and the rest save their entry at once
    (issue #1096).

    :param record: The entry, with its whole request and response.
    :raises Exception: Whatever saving the entry raised, if it couldn't be queued nor saved.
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
