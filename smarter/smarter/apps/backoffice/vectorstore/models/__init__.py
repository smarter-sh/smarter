"""
The Django models of the vectorstore app: vectorstores, their documents, and their snapshots.

:class:`VectorstoreMeta` is the resource that a Vectorstore manifest declares. :class:`VectorstoreDocument` and
:class:`VectorstoreSnapshot` belong to it, and are deleted with it.
"""

from .document import (
    PAGE_BREAK,
    VectorstoreDocument,
    VectorstoreDocumentSource,
    VectorstoreDocumentStatus,
)
from .snapshot import VectorstoreSnapshot, VectorstoreSnapshotStatus
from .vectorstore_meta import (
    VectorstoreBackendKind,
    VectorstoreHostingKind,
    VectorstoreMeta,
    VectorstoreMetricKind,
    VectorstoreStatus,
)

__all__ = [
    "PAGE_BREAK",
    "VectorstoreBackendKind",
    "VectorstoreDocument",
    "VectorstoreDocumentSource",
    "VectorstoreDocumentStatus",
    "VectorstoreHostingKind",
    "VectorstoreMeta",
    "VectorstoreMetricKind",
    "VectorstoreSnapshot",
    "VectorstoreSnapshotStatus",
    "VectorstoreStatus",
]
