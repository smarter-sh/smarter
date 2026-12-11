SAMJournal
================

.. autoclass:: smarter.lib.journal.models.SAMJournal
   :members:
   :undoc-members:
   :show-inheritance:

.. autoclass:: smarter.lib.journal.models.SAMJournalManager
   :members:

.. autoclass:: smarter.lib.journal.models.SAMJournalBlob
   :members:
   :undoc-members:
   :show-inheritance:

.. autoclass:: smarter.lib.journal.models.SAMJournalBlobManager
   :members:

Document Storage
----------------

.. automodule:: smarter.lib.journal.storage
   :members:

Journal Sources
---------------

.. automodule:: smarter.lib.journal.sources
   :members:

.. automodule:: smarter.apps.prompt.journal
   :members:

The Request's Entry
-------------------

A request that costs tokens opens a :func:`~smarter.lib.journal.context.journal_context` with the record locator of
the resource that it was sent to, e.g. an LLMClient's or a Proxy's. The context chooses the entry's key up front,
while the ``ENABLE_JOURNAL`` switch is on, so that every :class:`~smarter.apps.account.models.Charge` that the request
queues carries it (``Charge.journal_key``), and the entry, written when the response is, records the resource
(``SAMJournal.resource_locator``) and the Smarter API key that authenticated the request
(``SAMJournal.api_key_locator``). A Guardrail's own LLM call is an entry of its own, with the thing ``Guardrail`` and
the command ``prompt``, whose ``resource_locator`` is the Guardrail's
(:mod:`smarter.apps.guardrail.services.charges`).

.. automodule:: smarter.lib.journal.context
   :members:

Retention
---------

An entry is kept for ``smarter_settings.platform_journal_retention_months`` months
(``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS``, 12 by default). Celery Beat's daily ``prune_journal_entries`` deletes
older entries, and the charges that carry their keys, since the usage reports join the two.

.. automodule:: smarter.lib.journal.retention
   :members:

Celery Tasks
------------

.. automodule:: smarter.lib.journal.tasks
   :members:
   :no-index:

.. automodule:: smarter.lib.journal.tasks.queue
   :members:

.. automodule:: smarter.lib.journal.tasks.entries
   :members:

.. automodule:: smarter.lib.journal.tasks.blobs
   :members:

.. automodule:: smarter.lib.journal.tasks.retention
   :members:
