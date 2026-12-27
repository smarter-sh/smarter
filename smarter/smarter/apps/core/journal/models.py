"""
The database model of the Smarter Journal: the record of what people and programs asked of the platform.

:class:`SAMJournal` is the audit log itself, with one row for each request, and its docstring explains what the journal
is for and what each column means. Start there. :class:`SAMJournalManager` creates the rows.

An entry's request and response are stored whole, as JSON, in the columns that :data:`DOCUMENT_FIELDS` names.

**How an entry is made**

1. A view returns a :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse`, which queues the entry while
   the ``ENABLE_JOURNAL`` waffle switch is on.
2. A Celery worker saves it, with :func:`smarter.apps.core.journal.tasks.entries.create_journal_entry`.
3. After twelve months, by default, :mod:`smarter.apps.core.journal.retention` deletes it.

Smarter never changes an entry after it has been saved.
"""

from typing import Optional

from django.conf import settings
from django.db import models
from django.utils import timezone
from pydantic import JsonValue

from smarter.common.utils import hash_factory
from smarter.lib import logging
from smarter.lib.json import SmarterJSONEncoder

from .enum import SmarterJournalCliCommands, SmarterJournalThings

logger = logging.getSmarterLogger(__name__)

DOCUMENT_FIELDS = ("request", "response")
"""The columns of :class:`SAMJournal` that hold its documents: a query that lists entries defers them."""


class SAMJournalManager(models.Manager["SAMJournal"]):
    """
    Creates and finds the entries of the journal, as ``SAMJournal.objects``.

    :meth:`create_entry` is the way to save a new entry. The task that a journaled response queues calls it, in
    :func:`~smarter.apps.core.journal.tasks.entries.write_journal_entry`, and tests call it to set up an entry. To
    record a request from other code, queue the entry with
    :func:`~smarter.apps.core.journal.tasks.queue.queue_journal_entry`, so that nobody waits for the database.

    Everything else is Django's default manager. A query that lists entries should defer their documents:

    .. code-block:: python

        SAMJournal.objects.filter(user=user).defer(*DOCUMENT_FIELDS)
    """

    def create_entry(self, request: JsonValue, response: JsonValue, **fields) -> "SAMJournal":
        """
        Save a new journal entry.

        :param request: The request, as serialized for the journal, with its credentials redacted.
        :param response: The JSON body of the response.
        :param fields: The entry's other fields, e.g. ``user``, ``thing``, ``command`` and ``status_code``.
        :returns: The saved entry.
        :raises django.db.IntegrityError: If an entry with the same ``key`` exists. The method never updates an entry.
        """
        entry = self.model(request=request, response=response, **fields)
        entry.save(force_insert=True)
        return entry


class SAMJournal(models.Model):
    """
    One entry of Smarter's audit log: who asked the platform to do what, when, and what it answered.

    An organization that lets people work with AI has to be able to say afterwards what happened. The journal is its
    security camera and its flight recorder: Smarter writes an entry for each request to its API, with the whole
    request and the whole response. In practice, people read it to find out:

    - who deleted an LLMClient last Tuesday, and from which API key the request came;
    - what a customer asked a company's help desk, and exactly what the LLM answered;
    - why ``smarter apply`` failed for a student, without asking the student to repeat it;
    - which LLMClients answer slowly, and which requests fail.

    **What is recorded**

    Every request that is answered with a :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse` is
    journaled while the ``ENABLE_JOURNAL`` switch is on: a command of the Smarter CLI, a prompt to an LLMClient, or a
    call of the web console's own API. A Celery task writes the entry, so the request doesn't wait for it.

    An entry contains what people typed, and what the LLM replied. Treat it as private data, and never copy its
    documents to a log. Old entries are deleted by :mod:`smarter.apps.core.journal.retention`.

    **Fields**

    - ``key``: the entry's id, 64 random characters, which :meth:`save` generates. The
      :class:`~smarter.apps.core.account.models.Charge` rows of the same request have it in their ``journal_key``,
      which connects what was said to what it cost.
    - ``created_at`` and ``duration_ms``: when the entry was made, and how long the request took, in milliseconds.
    - ``user``: who made the request, or null if it isn't known.
    - ``api_key_locator``: the record locator of the API key that authenticated the request. It is empty for somebody
      who was signed in to the web console.
    - ``command`` and ``thing``: the verb and the noun of the request, e.g. ``apply`` and ``LLMClient``. The values
      are those of :class:`~smarter.apps.core.journal.enum.SmarterJournalCliCommands` and
      :class:`~smarter.apps.core.journal.enum.SmarterJournalThings`.
    - ``resource_locator``: the record locator of the resource that the request was sent to, or empty.
    - ``request`` and ``response``: the two documents, as JSON. They can be large, so queries that list entries should
      defer them, with :data:`DOCUMENT_FIELDS`.
    - ``status_code``: the HTTP status of the response.

    **Example**

    .. code-block:: python

        # what a user deleted, newest first
        entries = SAMJournal.objects.filter(user=user, command=SmarterJournalCliCommands.DELETE.value)
        entries.defer(*DOCUMENT_FIELDS).order_by("-created_at")
    """

    key = models.CharField(primary_key=True, default=None, editable=False, max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now, null=True, db_index=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, blank=True, null=True, db_index=True)
    #: The id of :attr:`user`, which Django adds: None for an anonymous request.
    user_id: Optional[int]
    thing = models.CharField(
        max_length=24, choices=SmarterJournalThings.choices(), default=SmarterJournalThings.PROMPT.value, blank=True
    )
    command = models.CharField(
        max_length=24,
        choices=SmarterJournalCliCommands.choices(),
        blank=True,
        default=SmarterJournalCliCommands.PROMPT.value,
    )
    request = models.JSONField(
        encoder=SmarterJSONEncoder, null=True, help_text="The serialized http request, as the api received it."
    )
    response = models.JSONField(
        encoder=SmarterJSONEncoder, null=True, help_text="The response's JSON body, as the client received it."
    )
    status_code = models.PositiveSmallIntegerField(default=200)
    resource_locator = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_index=True,
        help_text=(
            "The record locator of the resource that the request was sent to, e.g. an LLMClient's, a Proxy's or a "
            "Guardrail's, or empty. The request's token charges carry the entry's key: see Charge.journal_key."
        ),
    )
    api_key_locator = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_index=True,
        help_text="The record locator of the Smarter API key that authenticated the request, or empty, e.g. for a session's.",
    )
    duration_ms = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "How long the request took, in milliseconds, until its response was ready, or, for a Proxy's, until the "
            "provider's response ended. Null if it isn't known, e.g. for a request from before it was recorded."
        ),
    )

    objects = SAMJournalManager()

    def save(self, *args, **kwargs):
        """
        Save the entry, giving it a random 64-character key if it has none.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
        """
        if not self.key:
            self.key = hash_factory(length=64)
        super().save(*args, **kwargs)
