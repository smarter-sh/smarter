"""The AppRecord model: something that a person requires of their app, or decided about it, or a note of App Builder's."""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .app_project import AppProject

MAXIMUM_TEXT_LENGTH = 500
"""The most characters of a record's text."""

MAXIMUM_REASON_LENGTH = 1000
"""The most characters of a record's reason."""

KEY_LENGTH = 8
"""The number of characters of a record's key."""


class AppRecord(TimestampedModel):
    """
    One requirement of a project's app, one decision about it, with its reason, or one of App Builder's own notes.

    A note is what App Builder worked out and would otherwise have to work out again: an idea that isn't settled, a
    question to come back to, an option that was rejected and why, or what a file of the person's says. Notes are kept out
    of the app's repository, and are deleted with the conversation that they came from.

    The LLM reads a project's active records in every prompt, however long ago they were made, so that it neither
    forgets one nor asks about it again. A record that no longer holds is withdrawn, never deleted, so that the
    project's history says what was changed and why.
    """

    class Kind(models.TextChoices):
        """What a record is."""

        REQUIREMENT = "requirement", "Requirement"
        DECISION = "decision", "Decision"
        NOTE = "note", "Note"

    class Status(models.TextChoices):
        """Whether a record still holds."""

        ACTIVE = "active", "Active"
        WITHDRAWN = "withdrawn", "Withdrawn"

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "key"], name="appbuilder_apprecord_unique"),
        ]

    project = models.ForeignKey(AppProject, on_delete=models.CASCADE, related_name="records")

    #: The record's name in its project, e.g. "3f2a91bc". The prompt makes it, so that the LLM can withdraw a record
    #: before a worker has saved it.
    key = models.CharField(max_length=KEY_LENGTH)

    kind = models.CharField(max_length=16, choices=Kind.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)

    #: What is required, was decided, or is worth remembering, e.g. "Only the clinic's staff may sign in."
    text = models.CharField(max_length=MAXIMUM_TEXT_LENGTH)

    #: Why, in the person's own terms, or empty.
    reason = models.CharField(max_length=MAXIMUM_REASON_LENGTH, default="", blank=True)

    #: Why it no longer holds, or empty while it does.
    withdrawn_reason = models.CharField(max_length=MAXIMUM_REASON_LENGTH, default="", blank=True)

    def __str__(self) -> str:
        return f"AppRecord {self.key} of project {self.project_id}"  # type: ignore[attr-defined]


__all__ = ["KEY_LENGTH", "MAXIMUM_REASON_LENGTH", "MAXIMUM_TEXT_LENGTH", "AppRecord"]
