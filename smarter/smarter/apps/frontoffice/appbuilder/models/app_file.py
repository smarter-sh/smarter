"""The AppFile model: one file of a project, e.g. its design document, or a manifest."""

import hashlib
from typing import Literal, Optional

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .app_project import AppProject

MAXIMUM_PATH_LENGTH = 255
"""The most characters of a file's path."""

ManifestState = Literal["new", "modified", "applied", "deleted"]
"""
How a manifest compares with what App Builder last applied to the platform.

- ``new``: it was never applied.
- ``modified``: it changed since it was applied.
- ``applied``: it is as it was applied.
- ``deleted``: it was deleted from the project, and the resource that it made is still on the platform.
"""


def content_digest(content: str) -> str:
    """
    Return a file's SHA-256, by which a manifest is compared with what was applied.

    :param content: The file's text.
    :returns: The digest, as 64 hexadecimal characters.
    """
    data = content.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def manifest_state(content: str, applied_digest: str, is_deleted: bool) -> Optional[ManifestState]:
    """
    Return how a manifest compares with what was last applied.

    :param content: The manifest, as the project has it.
    :param applied_digest: The digest of what was last applied, or empty if it never was.
    :param is_deleted: Whether it was deleted from the project.
    :returns: The state, or None for a manifest that was deleted before it was ever applied, of which nothing is left.
    """
    if is_deleted:
        return "deleted" if applied_digest else None
    if not applied_digest:
        return "new"
    if content_digest(content) == applied_digest:
        return "applied"
    return "modified"


class AppFile(TimestampedModel):
    """
    A file of a project, by its path in the app's repository, e.g. ``docs/Design.md``.

    App Builder's worker writes it (:func:`smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_file`). Two
    writes of one prompt may reach two workers in either order, so each names the moment it was made, and
    :attr:`written_at` keeps an earlier one from replacing a later one. For the same reason a deleted file keeps its row.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "path"], name="appbuilder_appfile_unique"),
        ]

    project = models.ForeignKey(AppProject, on_delete=models.CASCADE, related_name="files")

    #: The file's path, relative to the repository's root.
    path = models.CharField(max_length=MAXIMUM_PATH_LENGTH)

    #: The file's text.
    content = models.TextField(default="", blank=True)

    #: When App Builder wrote this content, or deleted the file.
    written_at = models.DateTimeField()

    #: The digest of the content that the template generated (:func:`content_digest`), or empty for any other file.
    generated_digest = models.CharField(max_length=64, default="", blank=True)

    #: The digest of the content that the connected folder and this row last both had, or empty
    #: (:mod:`smarter.apps.frontoffice.appbuilder.folder.sync`).
    synced_digest = models.CharField(max_length=64, default="", blank=True)

    #: Whether App Builder deleted the file.
    is_deleted = models.BooleanField(default=False)

    #: A manifest's kind, e.g. ``LLMClient``, or empty for any other file.
    kind = models.CharField(max_length=64, default="", blank=True)

    #: A manifest's ``metadata.name``, or empty for any other file.
    name = models.CharField(max_length=255, default="", blank=True)

    #: The digest of the content that was last applied to the platform (:func:`content_digest`), or empty.
    applied_digest = models.CharField(max_length=64, default="", blank=True)

    #: When it was last applied, or null.
    applied_at = models.DateTimeField(null=True, blank=True)

    #: Why the last attempt to apply it failed, or empty.
    apply_error = models.TextField(default="", blank=True)

    @property
    def state(self) -> Optional[ManifestState]:
        """How the file, if it is a manifest, compares with what was applied: see :func:`manifest_state`."""
        return manifest_state(self.content, self.applied_digest, self.is_deleted)

    @property
    def is_as_generated(self) -> bool:
        """Whether the template generated the file, and nothing has changed it since."""
        if self.is_deleted or not self.generated_digest:
            return False
        return content_digest(self.content) == self.generated_digest

    def __str__(self) -> str:
        return f"AppFile {self.pk} of project {self.project_id}"  # type: ignore[attr-defined]


__all__ = ["MAXIMUM_PATH_LENGTH", "AppFile", "ManifestState", "content_digest", "manifest_state"]
