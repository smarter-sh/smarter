"""
The progress of a user's data export: the manifest of every resource they own, zipped and emailed to them.

A user starts one with Download My Data, in the web console's user menu.
:func:`~smarter.apps.core.account.tasks.queue.queue_create_data_export` creates a :class:`DataExport` row and queues the
Celery task :func:`~smarter.apps.core.account.tasks.data_exports.create_data_export`, which updates the row as it works.
The console polls the row, and shows each step.

Everything else is in :mod:`smarter.apps.core.account.data_export.export`: how the zip file is built, how often a user
may export, and how long the emailed link works.
"""

from datetime import datetime, timedelta
from typing import Optional

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from smarter.lib.django.models import TimestampedModel

DATA_EXPORT_STALE_AFTER = timedelta(minutes=15)
"""
The age at which an unfinished export counts as abandoned, e.g. because its worker was restarted.

The user may then start another.
"""


class DataExportStatus(models.TextChoices):
    """
    The outcome of a data export so far, stored in ``DataExport.status``.

    ``queue_create_data_export()`` creates an export as ``queued``, and ``run_data_export()``, in a Celery worker, makes
    the other changes. An api client reads it as the ``status`` of an export.

    - ``queued``: the export is waiting for a worker.
    - ``running``: a worker is building it. ``DataExportStep`` says how far it is.
    - ``succeeded``: the zip file is stored, and its link was emailed to the user.
    - ``failed``: a step raised an error, and ``DataExport.error`` holds its message. The export isn't retried, but the
      user can start another.

    An export whose worker was restarted stays ``queued`` or ``running`` for ever. ``DataExport.is_stale`` recognizes it
    by its age.
    """

    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class DataExportStep(models.TextChoices):
    """
    The step that a data export is on, in the order in which it takes them.

    ``run_data_export()`` sets each step before it starts the work, and the web console's Download My Data dialog shows
    an illustration of it. ``queued`` precedes the first step, and ``done`` follows the last one of an export that
    succeeded.

    A failed export keeps the step at which it failed, so the step alone doesn't tell whether an export is still
    running. Read it together with ``DataExportStatus``.
    """

    QUEUED = "queued", "Waiting for a worker"
    INVENTORY = "inventory", "Finding every resource that the user owns"
    MANIFESTS = "manifests", "Writing each resource's manifest"
    ARCHIVE = "archive", "Zipping the manifests"
    UPLOAD = "upload", "Saving the zip file to private storage"
    EMAIL = "email", "Emailing the user a download link"
    DONE = "done", "Done"


class DataExport(TimestampedModel):
    """
    A user's request for a copy of everything that they own on Smarter, and what became of it.

    People need to take their work with them: an employee who changes companies, a student at the end of a course, or
    a user who wants a backup before a major change. A data export collects the manifest of every resource that the
    user owns, in every account that they belong to, into one zip file, and emails the user a link to it. The user can
    apply the manifests again on any Smarter platform. The values of Secrets are left out, because anybody who has the
    link can download the file, so the user must set them again.

    A large export takes minutes, so a Celery worker builds it in the background, and the row records its progress, as
    the tracking page of a parcel does: queued, then running, then succeeded or failed. The web console and the REST
    API read the row to show the progress. The rows also limit how many exports a user may start in a day.

    :func:`~smarter.apps.core.account.tasks.queue.queue_create_data_export` creates the row, and
    :func:`~smarter.apps.core.account.data_export.export.run_data_export` updates it.

    **Fields**

    - ``user``: the user whose resources are exported, from every account that they belong to.
    - ``status`` and ``step``: a :class:`DataExportStatus` and a :class:`DataExportStep`.
    - ``resource_count``: the number of resources that the user owns. ``manifest_count`` is the number of manifests
      written so far, and ``failed_count`` the number of resources whose manifest couldn't be written. A failed manifest
      doesn't stop the export.
    - ``size_bytes``: the size of the zip file, once it is built.
    - ``object_key``: the zip file's key in private storage. It is empty before the upload, and after the file is
      deleted.
    - ``expires_at``: when the emailed link stops working. It is null until the upload.
    - ``completed_at``: when the export succeeded or failed.
    - ``error``: the error that stopped a failed export, or an empty string.

    Use :attr:`is_in_progress` to decide whether the user must wait. It treats an export that was abandoned by its
    worker as over, although its status is still ``queued`` or ``running``.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="data_exports")
    status = models.CharField(max_length=16, choices=DataExportStatus, default=DataExportStatus.QUEUED)
    step = models.CharField(max_length=16, choices=DataExportStep, default=DataExportStep.QUEUED)
    resource_count = models.PositiveIntegerField(default=0)
    manifest_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    size_bytes = models.PositiveBigIntegerField(default=0)
    object_key = models.CharField(max_length=255, blank=True, default="")
    expires_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True, default="")

    class Meta:
        """Metadata for the model."""

        verbose_name = "Data Export"
        verbose_name_plural = "Data Exports"
        ordering = ("-created_at",)

    def __str__(self) -> str:
        """
        Return the export's id, user id and status, e.g. ``data export 7 of user_id=42 (succeeded)``.

        It is written to logs, so it doesn't include the username.
        """
        return f"data export {self.pk} of user_id={self.user_id} ({self.status})"  # type: ignore[attr-defined]

    @property
    def is_finished(self) -> bool:
        """
        Return whether the export succeeded or failed.

        :returns: False while the export is queued or running.
        """
        finished = (DataExportStatus.SUCCEEDED, DataExportStatus.FAILED)
        return self.status in finished

    @property
    def is_stale(self) -> bool:
        """
        Return whether the export was abandoned: it is unfinished, and older than :data:`DATA_EXPORT_STALE_AFTER`.

        :returns: False for a finished export, and for one that hasn't been saved.
        """
        if self.is_finished:
            return False
        if self.created_at is None:
            # not saved yet.
            return False
        age = timezone.now() - self.created_at
        return age > DATA_EXPORT_STALE_AFTER

    @property
    def is_in_progress(self) -> bool:
        """
        Return whether the export is queued or running, and wasn't abandoned.

        :returns: True if the user has to wait for this export before they start another.
        """
        if self.is_finished:
            return False
        return not self.is_stale

    def link_expires_in(self, now: Optional[datetime] = None) -> Optional[timedelta]:
        """
        Return how much longer the emailed link works.

        :param now: The current time. Defaults to ``timezone.now()``.
        :returns: The time left, or None if there is no link, or it has expired.
        """
        if self.expires_at is None:
            return None
        now = now or timezone.now()
        remaining = self.expires_at - now
        if remaining.total_seconds() <= 0:
            return None
        return remaining
