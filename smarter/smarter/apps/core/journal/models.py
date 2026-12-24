"""
The Django models of the Smarter Journal, the audit log of the Smarter api's requests and responses.

Each :class:`SAMJournal` entry is queued by
:class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse` while the ``ENABLE_JOURNAL``
switch is on, and written by a Celery task, :func:`smarter.apps.core.journal.tasks.entries.create_journal_entry`.
Each entry stores its request and its response whole, as JSON.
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
    """The manager of :class:`SAMJournal`."""

    def create_entry(self, request: JsonValue, response: JsonValue, **fields) -> "SAMJournal":
        """
        Create a journal entry with its documents.

        :param request: The serialized http request.
        :param response: The response's JSON body.
        :param fields: The entry's other fields, e.g. ``user``, ``thing``, ``command``, ``status_code``.
        :returns: The saved entry.
        """
        entry = self.model(request=request, response=response, **fields)
        entry.save(force_insert=True)
        return entry


class SAMJournal(models.Model):
    """
    Model representing a journal entry: one request to the Smarter api, and its response.

    Every request that is answered with a :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse`
    is journaled while the ``ENABLE_JOURNAL`` switch is on, whether it is a cli command (``api/v1/cli``),
    an LLMClient's prompt, or a console api. Each journal entry records the user responsible, the kind of
    entity affected, the command executed, the request and response documents, and the status code.

    The request and the response are stored whole, as JSON, in :attr:`request` and :attr:`response`.

    **Example:**

    Creating a new journal entry::

        entry = SAMJournal.objects.create_entry(
            user=request.user,
            thing=SmarterJournalThings.PROMPT.value,
            command=SmarterJournalCliCommands.CREATE.value,
            request={"data": "example"},
            response={"result": "success"},
            status_code=201
        )

    **See also:**

    - :func:`smarter.common.utils.hash_factory`: generates unique keys for journal entries.
    - :class:`smarter.apps.core.journal.enum.SmarterJournalCliCommands`: the valid CLI commands for journal entries.
    - :class:`smarter.apps.core.journal.enum.SmarterJournalThings`: the valid entity types for journal entries.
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
