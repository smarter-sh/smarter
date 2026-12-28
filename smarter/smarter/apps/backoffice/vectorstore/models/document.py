"""
The model of a vectorstore's documents, whose text is split into chunks, embedded, and loaded into the database.

:mod:`smarter.apps.backoffice.vectorstore.service` adds, loads and deletes them.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .vectorstore_meta import VectorstoreMeta

PAGE_BREAK = "\f"
"""The character that separates the pages of a document's content, so that each chunk can record its page."""


class VectorstoreDocumentSource(models.TextChoices):
    """How a document was added to its vectorstore."""

    UPLOAD = "upload", "Upload"
    """A file that was uploaded in a request."""

    URL = "url", "URL"
    """A public url, which Smarter fetched."""

    TEXT = "text", "Text"
    """Text that was sent in a request."""

    FILE = "file", "File"
    """A local file, which the ``load_vectorstore_documents`` command added."""


class VectorstoreDocumentStatus(models.TextChoices):
    """The lifecycle of a document, from its addition to its deletion."""

    PENDING = "pending", "Pending"
    """Its text is stored, and waits to be loaded."""

    LOADING = "loading", "Loading"
    """It is being split into chunks, embedded and loaded."""

    LOADED = "loaded", "Loaded"
    """Its chunks are in the vector database."""

    FAILED = "failed", "Failed"
    """It could not be loaded.

    ``status_message`` says why.
    """

    DELETING = "deleting", "Deleting"
    """It is being deleted, after its chunks are removed from the vector database."""


class VectorstoreDocument(TimestampedModel):
    """
    A document of a vectorstore, e.g. a PDF.

    Its text is extracted when it is added, and stored here, rather than the original file. So proprietary documents are
    never written to file storage, and a document can be loaded again, e.g. after the embeddings model changes. The ids
    of its chunks in the vector database are derived from the document, by :meth:`chunk_id`, so that they can be
    replaced and removed.

    A vectorstore can't have two documents with the same text.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "Vectorstore Document"
        verbose_name_plural = "Vectorstore Documents"
        constraints = [
            models.UniqueConstraint(fields=["vectorstore", "sha256"], name="vectorstore_vectorstoredocument_unique"),
        ]

    vectorstore = models.ForeignKey(VectorstoreMeta, on_delete=models.CASCADE, related_name="documents")
    name = models.CharField(max_length=255, help_text="e.g. a file name, or a URL.")
    source = models.CharField(max_length=10, choices=VectorstoreDocumentSource)
    content_type = models.CharField(max_length=100, blank=True, default="")
    content = models.TextField(help_text="The extracted text. Pages are separated by form feeds.")
    sha256 = models.CharField(max_length=64, help_text="Of the content, so that a document is not loaded twice.")
    size_bytes = models.PositiveBigIntegerField(default=0, help_text="Of the original file.")
    metadata = models.JSONField(default=dict, blank=True, help_text="Stored with each chunk, for filtered search.")
    status = models.CharField(
        max_length=10, choices=VectorstoreDocumentStatus, default=VectorstoreDocumentStatus.PENDING
    )
    status_message = models.TextField(blank=True, default="")
    chunk_count = models.PositiveIntegerField(default=0, help_text="The number of chunks in the vector database.")
    loaded_at = models.DateTimeField(null=True, blank=True)

    @property
    def pages(self) -> list[str]:
        """The document's text, split into pages at :data:`PAGE_BREAK`.

        A document without pages is one.
        """
        return self.content.split(PAGE_BREAK)

    def chunk_id(self, index: int) -> str:
        """
        Return the id of a chunk in the vector database.

        Qdrant requires a UUID or an integer, so the id is a UUID that is derived from the vectorstore, the document and
        the chunk's index. The same chunk always has the same id.

        :param index: The chunk's position in the document, from 0.
        :returns: The id.
        """
        # pylint: disable=C0415
        import uuid

        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"smarter:vectorstore:{self.vectorstore_id}:{self.pk}:{index}"))  # type: ignore[attr-defined]

    def chunk_ids(self, count: int = 0) -> list[str]:
        """
        Return the ids of the document's chunks in the vector database.

        :param count: The number of chunks, or 0 for the document's ``chunk_count``.
        :returns: The ids, in the order of the chunks. See :meth:`chunk_id`.
        """
        return [self.chunk_id(i) for i in range(count or self.chunk_count)]

    def __str__(self) -> str:
        """
        Return the vectorstore's name, the document's name and its status.

        :returns: For example, ``manuals: guide.pdf (loaded)``.
        """
        return f"{self.vectorstore.name}: {self.name} ({self.status})"


__all__ = ["VectorstoreDocument", "VectorstoreDocumentSource", "VectorstoreDocumentStatus", "PAGE_BREAK"]
