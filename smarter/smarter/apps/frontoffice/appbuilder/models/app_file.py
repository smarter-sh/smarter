"""
The files of an app: how Smarter stores a repository in its database.

Each project has a repository, which contains the design document, the manifests, and the instructions for AI agents.
Connecting a folder is optional, so the database contains the full text of every file, as one :class:`AppFile` each.

**How Smarter detects changes**

Smarter often needs to know whether a file has changed since a particular event. For each event, :class:`AppFile` stores
a digest of the file's text at the time, which :func:`content_digest` computes. If the digest of the current text is
different, the file has changed since:

- ``applied_digest``: since the manifest was applied to the platform. :func:`manifest_state` compares the two, and
  returns a :data:`ManifestState`, such as ``modified``.
- ``generated_digest``: since Smarter generated the file from the template.
- ``synced_digest``: since the file was identical to the copy in the user's folder.
  :mod:`smarter.apps.frontoffice.appbuilder.folder.sync` explains the comparison.
"""

import hashlib
from typing import Literal, Optional

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .app_project import AppProject

MAXIMUM_PATH_LENGTH = 255
"""The maximum length of a file's path, in characters."""

ManifestState = Literal["new", "modified", "applied", "deleted"]
"""The state of a manifest relative to the version that App Builder last applied to the platform.

- ``new``: it was never applied.
- ``modified``: it was modified after it was last applied.
- ``applied``: it is identical to the version that was last applied.
- ``deleted``: it was deleted from the project after it was applied, so its resource may still exist on the platform.
"""


def content_digest(content: str) -> str:
    """
    Return the SHA-256 digest of a file's text, which is used to detect changes.

    :param content: The file's text.
    :returns: The digest, as 64 hexadecimal characters.
    """
    data = content.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def manifest_state(content: str, applied_digest: str, is_deleted: bool) -> Optional[ManifestState]:
    """
    Return the state of a manifest relative to the version that was last applied.

    :param content: The manifest's current text in the project.
    :param applied_digest: The digest of the version that was last applied, or empty if it was never applied.
    :param is_deleted: Whether the manifest was deleted from the project.
    :returns: The state, or None if the manifest was deleted without ever having been applied.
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
    A file of a project, identified by its path in the app's repository, e.g. ``docs/Design.md``.

    If the file is a manifest, ``kind`` and ``name`` identify the resource that the manifest declares, and :attr:`state`
    compares the manifest with the version that was last applied. For any other file, ``kind`` and ``name`` are empty.

    **Writing a file.** Celery tasks write these rows (:mod:`smarter.apps.frontoffice.appbuilder.tasks.projects`), and
    may run out of order. Each write therefore specifies the time at which it was made, and is discarded if
    :attr:`written_at` shows that the row already has a later version. For the same reason, the row of a deleted file is
    kept, and marked with :attr:`is_deleted`.

    **The template's text.** App Builder follows ``CLAUDE.md`` and the skills as Smarter generated them, even if the
    files have changed since. Call :meth:`keep_template_text` before each change of ``content``, so that
    :attr:`template_text` still returns the generated text.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "path"], name="appbuilder_appfile_unique"),
        ]

    project = models.ForeignKey(AppProject, on_delete=models.CASCADE, related_name="files")

    #: The file's path, relative to the root of the repository.
    path = models.CharField(max_length=MAXIMUM_PATH_LENGTH)

    #: The file's text.
    content = models.TextField(default="", blank=True)

    #: The time at which this version of the file was written, or the file was deleted.
    written_at = models.DateTimeField()

    #: The digest (:func:`content_digest`) of the text that was generated from the template, or empty for any other
    #: file.
    generated_digest = models.CharField(max_length=64, default="", blank=True)

    #: The text that was generated from the template, if the file was changed or deleted since. It is empty for a file that
    #: is as generated, whose :attr:`content` is the template's text, and for a file that is not the template's.
    generated_content = models.TextField(default="", blank=True)

    #: The digest that this row and the connected folder's copy had when they were last in sync, or empty if they never
    #: were (:mod:`smarter.apps.frontoffice.appbuilder.folder.sync`).
    synced_digest = models.CharField(max_length=64, default="", blank=True)

    #: Whether the file was deleted from the project.
    is_deleted = models.BooleanField(default=False)

    #: A manifest's kind, e.g. ``LLMClient``, or empty for any other file.
    kind = models.CharField(max_length=64, default="", blank=True)

    #: A manifest's ``metadata.name``, or empty for any other file.
    name = models.CharField(max_length=255, default="", blank=True)

    #: The digest (:func:`content_digest`) of the manifest that was last applied to the platform, or empty.
    applied_digest = models.CharField(max_length=64, default="", blank=True)

    #: The time at which the manifest was last applied successfully, or null.
    applied_at = models.DateTimeField(null=True, blank=True)

    #: The error message of the last attempt to apply the manifest, or empty if it succeeded or the file changed since.
    apply_error = models.TextField(default="", blank=True)

    @property
    def state(self) -> Optional[ManifestState]:
        """The state of a manifest relative to the version that was last applied.

        See :func:`manifest_state`.
        """
        return manifest_state(self.content, self.applied_digest, self.is_deleted)

    @property
    def is_as_generated(self) -> bool:
        """Whether the file was generated from the template and has not been modified since."""
        if self.is_deleted or not self.generated_digest:
            return False
        return content_digest(self.content) == self.generated_digest

    @property
    def template_text(self) -> str:
        """The text that the template generated, or an empty string if the file is not the template's."""
        if self.is_as_generated:
            return self.content
        return self.generated_content

    def keep_template_text(self) -> None:
        """
        Keep the template's text, before the file is changed or deleted.

        App Builder follows the template's ``CLAUDE.md`` and skills, whatever the file contains later. Call this method
        before each change of :attr:`content`. The row is modified, but not saved.
        """
        self.generated_content = self.template_text

    def __str__(self) -> str:
        """Return the ids of the file and its project, without its path, which is private."""
        return f"AppFile {self.pk} of project {self.project_id}"  # type: ignore[attr-defined]


__all__ = ["MAXIMUM_PATH_LENGTH", "AppFile", "ManifestState", "content_digest", "manifest_state"]
