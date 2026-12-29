"""
Constants of the Vectorstore manifest's models: its kind, and the defaults and limits of its fields.

:mod:`smarter.apps.backoffice.vectorstore.service` and :mod:`smarter.apps.backoffice.vectorstore.kubernetes` use the
same defaults for a ``spec`` that lacks a field.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.VECTORSTORE.value
"""The manifest's ``kind``: ``Vectorstore``."""

DEFAULT_QDRANT_IMAGE = "qdrant/qdrant:v1.19.1"
"""
The container image of a self-hosted Qdrant server, unless the manifest names one.

Its version matches that of the ``qdrant-client`` package.
"""
DEFAULT_STORAGE = "10Gi"
"""The size of a self-hosted server's volume, by default."""

DEFAULT_CPU = "500m"
"""The cpu request of a self-hosted server, by default."""

DEFAULT_MEMORY = "1Gi"
"""The memory request, and limit, of a self-hosted server, by default."""

DEFAULT_CHUNK_SIZE = 1000
"""The number of characters in each chunk of a document, by default."""

DEFAULT_CHUNK_OVERLAP = 200
"""The number of characters that consecutive chunks have in common, by default."""

DEFAULT_BATCH_SIZE = 64
"""The number of chunks in each request to the embeddings API, and in each write to the database, by default."""

DEFAULT_SNAPSHOT_INTERVAL_HOURS = 24
"""The number of hours between scheduled snapshots, by default."""

DEFAULT_SNAPSHOT_RETENTION = 7
"""The number of snapshots to keep, by default."""

MAX_DIMENSION = 20000
"""The largest number of dimensions that a vector may have."""

__all__ = ["MANIFEST_KIND"]
