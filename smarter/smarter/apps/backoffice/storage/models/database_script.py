"""The DatabaseScript model: one numbered SQL script that changes an app's database (ADR-054)."""

from django.conf import settings
from django.db import models

from smarter.lib.django.models import TimestampedModel

from .database import Database


class DatabaseScript(TimestampedModel):
    """
    One of the numbered SQL scripts that made a Database what it is.

    App Builder writes it, the person approves it, and a worker runs it once. A script that has run is never changed:
    a later change to the database is a new script.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Database scripts"
        ordering = ["database", "number"]
        constraints = [
            models.UniqueConstraint(fields=["database", "number"], name="storage_databasescript_unique"),
        ]

    class StatusChoices(models.TextChoices):
        """What has become of the script."""

        PROPOSED = "proposed", "Waits for approval"
        APPROVED = "approved", "Waits to run"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    database = models.ForeignKey(Database, on_delete=models.CASCADE, related_name="scripts")
    number = models.PositiveIntegerField(help_text="Its place in the order in which the scripts run, from 1.")
    name = models.CharField(max_length=100, help_text="What it does, in a few words, e.g. create_appointments.")
    sql = models.TextField(help_text="The SQL statements.")
    status = models.CharField(max_length=16, choices=StatusChoices.choices, default=StatusChoices.PROPOSED)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="approved_database_scripts",
        help_text="Who approved it.",
    )
    approved_at = models.DateTimeField(null=True, blank=True, help_text="When it was approved.")
    finished_at = models.DateTimeField(null=True, blank=True, help_text="When it finished, or failed.")
    error = models.TextField(blank=True, default="", help_text="Why it failed, in the database server's words.")
    backup = models.CharField(
        max_length=255, blank=True, default="", help_text="Where the private bucket holds the backup taken before it."
    )

    #: The foreign key's column, which Django adds. Declared for type checkers.
    database_id: int

    @property
    def file_name(self) -> str:
        """The script's file name in the app's repository, e.g. ``001-create-appointments.sql``."""
        words = self.name.replace("_", "-")
        return f"{self.number:03d}-{words}.sql"

    def __str__(self) -> str:
        return f"{self.database.name} {self.file_name}"


__all__ = ["DatabaseScript"]
