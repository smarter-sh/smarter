Smarter Journal
================

Smarter Journal is a core component of the Smarter Framework, responsible for creating
WORM (Write Once Read Many) structured and auditable
long-term storage of Smarter AI operations, including prompts, completions, metadata, and
resource management operations, among other features.

The journal is written on nearly every api request, and read only to investigate a rare incident,
so it is designed for writing. A journaled response doesn't save its entry: it chooses the entry's
key, returns it in the response's metadata, and queues the entry for a Celery worker, so the request
never waits on the database. The worker stores the entry's request and response as JSON.

Entries themselves are kept for ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months, 12 by default. Celery Beat runs
``prune_journal_entries`` daily, which deletes the older entries, and the token charges that carry their keys, since
the usage reports of Providers and Proxies join a request's entry to its charges by that key
(:func:`~smarter.apps.core.journal.context.journal_context`).

Journal Technical References
-----------------------------

.. toctree::
   :maxdepth: 1

   smarter-journal/package
   smarter-journal/enumerations
   smarter-journal/model
   smarter-journal/response
   smarter-journal/response-error
   smarter-journal/contract
   smarter-journal/serializers
   smarter-journal/api
   smarter-journal/signals
