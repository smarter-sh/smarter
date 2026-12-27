"""
Saving journal entries: the Celery task that writes a request to the audit log, and the record in which it is queued.

Writing an entry takes time, because it contains a whole request and a whole response, and the user who sent the request
gains nothing from waiting for it. The response therefore only queues the entry, and a worker writes it.

**What it provides**

- :class:`SAMJournalEntryRecord` is an entry on its way to the database, as JSON.
- :func:`create_journal_entry` is the task. Only :mod:`smarter.apps.core.journal.tasks.queue` queues it.
- :func:`report_lost_entry` tells the operator that a record could not be saved.
- :func:`write_journal_entry` saves a record. The task calls it, and so does the queue module when Celery's broker is
  unavailable.

**How it works**

1. A :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse` chooses the entry's key, creates the record,
   and queues it. The client receives the key with the response.
2. A worker runs the task, which validates the record, saves the :class:`~smarter.apps.core.journal.models.SAMJournal`
   row, and sends :data:`~smarter.apps.core.journal.signals.journal_entry_created`.
3. If the database is unavailable, Celery runs the task again after a delay, which grows with each attempt. Three
   retries are the default.
4. If the last attempt fails too, the task sends :data:`~smarter.apps.core.journal.signals.journal_entry_failed`, and
   the gap in the journal is logged as an ERROR.

**Rules**

- Running the task twice saves the entry once, because the key is chosen in advance, and an entry that exists is left as
  it is.
- An error of :data:`NOT_RETRYABLE` isn't retried, because it would fail in the same way again.
"""

from datetime import datetime
from typing import Optional

from django.db import DataError
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from smarter.apps.core.journal.const import TASK_NAME_PREFIX
from smarter.apps.core.journal.contract.const import JOURNAL_KEY_PATTERN
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.signals import (
    journal_entry_created,
    journal_entry_failed,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])

NOT_RETRYABLE = (DataError, ValidationError)
"""Errors that fail the same way on every retry, e.g. a value too long for its column, or an invalid record."""


class SAMJournalEntryRecord(BaseModel):
    """
    A journal entry on its way to the database: what is known about a request when its response is ready.

    :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse` creates one for each response that it
    journals. Code that journals something other than such a response creates its own, e.g.
    :mod:`smarter.apps.backoffice.proxy.journal` for a request that a Proxy forwarded. Each passes it to
    :func:`~smarter.apps.core.journal.tasks.queue.queue_journal_entry`, and a Celery worker saves it as a
    :class:`~smarter.apps.core.journal.models.SAMJournal` row.

    It travels to the worker as JSON. It therefore contains the user's id in place of the user, and only values that
    JSON can represent. An unknown field is refused.

    **Fields**

    - ``key``: the entry's id, which the client may already have received. It is chosen before the entry is queued,
      usually with :func:`~smarter.apps.core.journal.context.new_journal_key`.
    - ``created_at``: when the response was made. The entry may be saved later.
    - ``user_id``: who made the request, or None for an anonymous one.
    - ``thing`` and ``command``: the noun and the verb of the request. Each is blank if the view named none.
    - ``status_code`` and ``duration_ms``: how the request ended, and how long it took in milliseconds, or None if that
      isn't known.
    - ``request`` and ``response``: the two documents. Credentials must be redacted before the record is created.
    - ``api_key_locator`` and ``resource_locator``: the record locators of the Smarter API key that authenticated the
      request, and of the resource to which it was sent. Each is empty if there is none.
    """

    # the message of a ValidationError is logged, so it must not quote the request or the response.
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    key: str = Field(..., pattern=JOURNAL_KEY_PATTERN, description="SAMJournal.key, chosen by the response.")
    created_at: datetime = Field(..., description="When the response was made, not when the entry was saved.")
    user_id: Optional[int] = Field(
        None, description="SAMJournal.user: the user's id, or null for an anonymous request."
    )
    thing: str = Field(..., description="SAMJournal.thing, blank if the response has none.")
    command: str = Field(..., description="SAMJournal.command, blank if the response has none.")
    status_code: int = Field(..., ge=0, le=65535, description="SAMJournal.status_code: the http status.")
    request: JsonValue = Field(..., description="SAMJournal.request: the serialized http request.")
    response: JsonValue = Field(..., description="SAMJournal.response: the response's JSON body.")
    api_key_locator: str = Field(
        default="", max_length=255, description="SAMJournal.api_key_locator: the Smarter API key that authenticated it."
    )
    resource_locator: str = Field(
        default="",
        max_length=255,
        description="SAMJournal.resource_locator: the resource that the request was sent to.",
    )
    duration_ms: Optional[int] = Field(
        default=None, ge=0, description="SAMJournal.duration_ms: how long the request took, or null if it isn't known."
    )


def report_lost_entry(record: SAMJournalEntryRecord | dict[str, JsonValue], error: Exception) -> None:
    """
    Send ``journal_entry_failed`` for an entry that can't be saved, whose receiver logs the gap in the journal.

    :param record: The entry, or its JSON if it isn't a valid record.
    :param error: The error that prevented the entry from being saved.
    """
    if isinstance(record, SAMJournalEntryRecord):
        fields = record.model_dump(include={"user_id", "thing", "command", "status_code"})
    else:
        fields = dict(record)
    journal_entry_failed.send(
        sender=SAMJournal,
        user=fields.get("user_id"),
        thing=fields.get("thing"),
        command=fields.get("command"),
        status=fields.get("status_code"),
        request=None,
        response=None,
        error=error,
    )


def write_journal_entry(record: SAMJournalEntryRecord) -> Optional[SAMJournal]:
    """
    Save a journal entry, and send ``journal_entry_created``, unless the entry exists already.

    :param record: The entry, with its documents.
    :returns: The new entry, or None if an entry with the same key exists.
    """
    if SAMJournal.objects.filter(key=record.key).exists():
        logger.debug("journal entry %s exists already", record.key)
        return None
    fields = {
        "key": record.key,
        "created_at": record.created_at,
        "user_id": record.user_id,
        "thing": record.thing,
        "command": record.command,
        "status_code": record.status_code,
        "resource_locator": record.resource_locator,
        "api_key_locator": record.api_key_locator,
        "duration_ms": record.duration_ms,
    }
    journal = SAMJournal.objects.create_entry(record.request, record.response, **fields)
    journal_entry_created.send(sender=SAMJournal, journal=journal)
    return journal


@app.task(
    name=f"{TASK_NAME_PREFIX}.create_journal_entry",
    bind=True,
    autoretry_for=(Exception,),
    dont_autoretry_for=NOT_RETRYABLE,
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def create_journal_entry(self, record: dict[str, JsonValue]) -> None:
    """
    Celery task: save a journal entry.

    Any error is retried, with a growing delay, up to ``app_llmclient_tasks_celery_max_retries`` times, except those of
    :data:`NOT_RETRYABLE`. When an entry can't be saved and the task won't run again, it sends ``journal_entry_failed``,
    whose receiver logs the gap in the journal at ERROR.

    Queue it with :func:`~smarter.apps.core.journal.tasks.queue.queue_journal_entry`, never with ``delay()``.

    :param self: The task, which is bound.
    :param record: The entry, a :class:`SAMJournalEntryRecord` as JSON.
    :raises pydantic.ValidationError: If the record is invalid.
    """
    try:
        entry = SAMJournalEntryRecord.model_validate(record)
        write_journal_entry(entry)
    except Exception as e:
        is_final = isinstance(e, NOT_RETRYABLE) or self.request.retries >= self.max_retries
        if is_final:
            report_lost_entry(record, e)
        raise


__all__ = [
    "NOT_RETRYABLE",
    "SAMJournalEntryRecord",
    "create_journal_entry",
    "report_lost_entry",
    "write_journal_entry",
]
