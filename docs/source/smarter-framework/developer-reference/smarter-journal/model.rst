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

A cli command sent to one resource (``apply``, ``describe``, ``delete``, ``deploy``, ``undeploy`` or ``logs``) costs
no tokens, but names its resource too: the broker's response opens a
:func:`~smarter.lib.journal.context.journal_resource` with the resource's record locator
(:meth:`~smarter.lib.manifest.broker.abstract_broker_class.AbstractBroker.journal_resource_locator`), which sets the
locator and keeps the key. ``delete`` reads the locator before the resource is gone. A ``smarter prompt`` names its
LLMClient in each of the entries that it writes.

.. automodule:: smarter.lib.journal.context
   :members:

An entry also records how long the request took, in milliseconds (``SAMJournal.duration_ms``), which the latency report
reads. The first middleware notes when each request started. A request that Smarter makes for itself, e.g. the prompt that
a ``smarter prompt`` sends to its LLMClient, doesn't pass through the middleware, so its time is counted from when its
``journal_context`` was opened; and a Proxy passes the time until its provider's response ended. The time is null when
none of these is known.

.. automodule:: smarter.lib.journal.middleware
   :members:

An entry's message, the one line that the activity feeds and the cli history show for it, e.g. the error that it
answered:

.. automodule:: smarter.lib.journal.messages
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
