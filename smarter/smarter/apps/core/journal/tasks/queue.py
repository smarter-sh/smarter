"""
The one place that queues the Smarter Journal's Celery tasks.

Every task of the journal is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). So this module is where to look for what
queues a task, and the one place that a test patches so that nothing reaches a real worker. Celery Beat sends
``prune_journal_blobs`` by its name.
"""

from collections.abc import Sequence
from functools import partial

from django.db import transaction
from pydantic import JsonValue

from smarter.apps.core.journal.sources import SAMJournalSource, detach_sources
from smarter.lib import logging
from smarter.lib.celery_conf.publish import delay_through_breaker
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .entries import SAMJournalEntryRecord, create_journal_entry, write_journal_entry

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])
error_logger = logging.getSmarterLogger(__name__)
"""Logs whatever the waffle switches, for a journal entry that could not be queued."""


def queue_journal_entry(record: SAMJournalEntryRecord, sources: Sequence[SAMJournalSource] = ()) -> None:
    """
    Queue a journal entry, to be saved by a Celery worker.

    The values of the response's sources are left out of the queued entry, which names them instead,
    so that data that Smarter has already saved doesn't pass through the broker.

    If the entry can't be queued, e.g. because the broker is down, the whole entry is saved now
    instead: the response is slower, but the journal has no gap. The task goes through the broker's
    circuit breaker (:func:`smarter.lib.celery_conf.publish.delay_through_breaker`), so while Redis
    can't be reached, only the first request waits for the broker's timeout, and the rest save their
    entry at once (issue #1096).

    The entry is queued once the current transaction commits, so that the worker finds the rows of its sources.
    Outside a transaction, it is queued at once.

    :param record: The entry, with its whole response.
    :param sources: The parts of the response that the worker reads from the database.
    :raises Exception: Whatever saving the entry raised, if it couldn't be queued nor saved.
    """
    response, references = detach_sources(record.response, sources)
    queued = record.model_copy(update={"response": response, "sources": references})
    payload = queued.model_dump(mode="json")
    transaction.on_commit(partial(send_journal_entry, record, payload))


def send_journal_entry(record: SAMJournalEntryRecord, payload: dict[str, JsonValue]) -> None:
    """
    Send :func:`~smarter.apps.core.journal.tasks.entries.create_journal_entry` through the broker's breaker, or save the entry now.

    :func:`queue_journal_entry` calls it once the transaction commits.

    :param record: The entry, with its whole response, which is saved now if the task can't be sent.
    :param payload: The entry as it is queued, without its sources' values, as JSON.
    :raises Exception: Whatever saving the entry raised, if it couldn't be queued nor saved.
    """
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
