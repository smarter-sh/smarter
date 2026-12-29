"""
The model of a vectorstore's snapshots: Qdrant snapshots, and Pinecone backups.

Smarter records the snapshots here, and the vector database keeps their data.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .vectorstore_meta import VectorstoreMeta


class VectorstoreSnapshotStatus(models.TextChoices):
    """The state of a snapshot, from the request for it until it can be restored."""

    CREATING = "creating", "Creating"
    """The database is taking the snapshot."""

    READY = "ready", "Ready"
    """The snapshot can be restored."""

    FAILED = "failed", "Failed"
    """The snapshot could not be taken.

    ``status_message`` says why.
    """


class VectorstoreSnapshot(TimestampedModel):
    """
    A dump of a vectorstore's database, kept where the backend keeps it.

    A self-hosted Qdrant snapshot is a file on the server's own volume. Qdrant Cloud and Pinecone keep their own. Celery
    Beat takes them on the schedule of the manifest's ``spec.maintenance``, and deletes the oldest beyond its retention,
    and the owner can take one at any time.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "Vectorstore Snapshot"
        verbose_name_plural = "Vectorstore Snapshots"
        ordering = ["-created_at"]

    vectorstore = models.ForeignKey(VectorstoreMeta, on_delete=models.CASCADE, related_name="snapshots")
    name = models.CharField(max_length=255, help_text="The snapshot's name, or the backup's id, in the backend.")
    status = models.CharField(
        max_length=10, choices=VectorstoreSnapshotStatus, default=VectorstoreSnapshotStatus.CREATING
    )
    status_message = models.TextField(blank=True, default="")
    size_bytes = models.PositiveBigIntegerField(null=True, blank=True)
    vector_count = models.BigIntegerField(null=True, blank=True, help_text="At the time of the snapshot.")
    scheduled = models.BooleanField(default=True, help_text="Taken by Celery Beat, rather than on request.")

    def __str__(self) -> str:
        """
        Return the vectorstore's name, the snapshot's name and its status.

        :returns: For example, ``manuals: manuals-20261227-120000 (ready)``.
        """
        return f"{self.vectorstore.name}: {self.name} ({self.status})"


__all__ = ["VectorstoreSnapshot", "VectorstoreSnapshotStatus"]
