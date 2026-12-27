"""
The signals of the Journal app: the events of the audit log to which other code can react.

An organization may want to do something when the audit log changes or is read, e.g. alert its security team when
somebody reads an entry. The journal announces these events with Django signals, so that such code can be added without
changing the journal.

- :data:`journal_entry_created`: a request was recorded.
- :data:`journal_entry_failed`: a request could not be recorded, which leaves a gap in the log.
- :data:`journal_entry_accessed`: somebody read an entry with the REST API.
- :data:`journal_entries_listed`: somebody listed entries with the REST API.

:mod:`smarter.apps.core.journal.receivers` logs each of them. Reading an entry in the Django admin or in a report of the
web console sends no signal.
"""

from django.dispatch import Signal

journal_entry_created = Signal()
"""
Signal sent when a journal entry is saved.

It is sent by the Celery worker that saves the entry, or by the journaled response itself, when the
entry could not be queued.

**Arguments:**

- ``journal`` (:class:`~smarter.apps.core.journal.models.SAMJournal`): The new journal entry.

Example::

    journal_entry_created.send(sender=SAMJournal, journal=journal)
"""

journal_entry_failed = Signal()
"""
Signal sent when a journal entry could not be saved.

The code that made the entry sends it if the entry could be neither queued nor saved. That is normally a journaled
response, which is then returned without a key. It can also be the code that journals a Proxy's request, or a resource's
own LLM call. The Celery task sends it when its last attempt fails, or if the entry isn't valid. The queue sends it if the
entry was lost after its transaction had committed.

**Arguments:**

- ``user`` (``int``): The id of the user who made the request, or None for an anonymous request.
- ``thing`` (``str``): The journal's thing, e.g. Guardrail.
- ``command`` (``str``): The journal's command, e.g. apply.
- ``status`` (``int``): The response's http status.
- ``request`` (``HttpRequest``): The request, or None if the sender has none, as the task.
- ``response`` (``dict``): The response's JSON, or None if it could not be serialized, or from the task.
- ``error`` (``Exception``): The error that prevented the entry from being saved.

Example::

    journal_entry_failed.send(
        sender=self.__class__,
        user=user,
        thing=thing,
        command=command,
        status=status,
        request=request,
        response=response,
        error=e,
    )
"""

journal_entry_accessed = Signal()
"""
Signal sent when a journal entry is read through the journal api.

Journal entries hold user content, e.g. prompts, manifests and LLM responses, so every read is signaled.

**Arguments:**

- ``journal`` (:class:`~smarter.apps.core.journal.models.SAMJournal`): The journal entry that was read.
- ``user`` (``User``): The user who read it.

Example::

    journal_entry_accessed.send(sender=self.__class__, journal=journal, user=request.user)
"""

journal_entries_listed = Signal()
"""
Signal sent when journal entries are listed through the journal api.

**Arguments:**

- ``user`` (``User``): The user who listed them.
- ``count`` (``int``): The number of entries that match the request's search.

Example::

    journal_entries_listed.send(sender=self.__class__, user=request.user, count=count)
"""
