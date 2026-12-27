"""
The contract of the Smarter Journal: the JSON that clients can rely on in a journaled response and a journal entry.

The ``smarter`` command line, the SDKs and customers' own programs read the platform's responses, and are updated
independently of it. They need a promise about what a response contains. This package is that promise, and the platform
builds its responses from it, so that the two can't differ.

- :mod:`~smarter.apps.core.journal.contract.models` defines the JSON, as Pydantic models: the ``api`` and ``metadata``
  that each journaled response has, the ``error`` of one that failed, and a journal entry.
- :mod:`~smarter.apps.core.journal.contract.schema` generates ``journal-contract.schema.json`` from the models. The SDKs
  keep a copy of it, and test themselves against it.
- :mod:`~smarter.apps.core.journal.contract.const` has the path of that file, and the format of a journal entry's key.

The package exports the models of the responses. Import those of the journal's REST API, such as
:class:`~smarter.apps.core.journal.contract.models.SAMJournalApiPage`, from the ``models`` module.

See :doc:`The Smarter Journal </smarter-framework/smarter-api/smarter-journal>`.
"""

from .models import (
    SAMJournalApiEnvelope,
    SAMJournalApiErrorBody,
    SAMJournalApiErrorResponse,
    SAMJournalApiMetadata,
    SAMJournalApiOrmModel,
    SAMJournalApiResponse,
)

__all__ = [
    "SAMJournalApiEnvelope",
    "SAMJournalApiErrorBody",
    "SAMJournalApiErrorResponse",
    "SAMJournalApiMetadata",
    "SAMJournalApiOrmModel",
    "SAMJournalApiResponse",
]
