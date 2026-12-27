"""
Version 1 of the journal's REST API, for superusers: ``/api/v1/journal/``.

- :mod:`~smarter.apps.core.journal.api.v1.views` contains the two views: the list of entries, and one entry with its
  documents.
- :mod:`~smarter.apps.core.journal.api.v1.urls` contains their URLs, and the names with which other code builds them.

The JSON of the responses is defined in :mod:`smarter.apps.core.journal.contract.models`.
"""
