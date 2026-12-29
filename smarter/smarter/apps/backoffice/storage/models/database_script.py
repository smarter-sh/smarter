"""
The DatabaseScript model, a numbered SQL script that changes the structure of an app's database (ADR-054).

The scripts of a Database are its migration history. The functions that create, approve and run them are in
:mod:`smarter.apps.backoffice.storage.scripts`.
"""

from django.conf import settings
from django.db import models

from smarter.lib.django.models import TimestampedModel

from .database import Database


class DatabaseScript(TimestampedModel):
    """
    A numbered SQL script that defines or changes the structure of a Database.

    App Builder writes the script, the Database's owner approves it, and a Celery worker runs it. Once a script has run
    successfully it is immutable, and any further change to the database requires a new script. A script that failed can
    be rewritten, and must then be approved again.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Database scripts"
        ordering = ["database", "number"]
        constraints = [
            models.UniqueConstraint(fields=["database", "number"], name="storage_databasescript_unique"),
        ]

    class StatusChoices(models.TextChoices):
        """The stages of a script's life, from proposal to completion."""

        PROPOSED = "proposed", "Waits for approval"
        """The script awaits the approval of the Database's owner."""

        APPROVED = "approved", "Waits to run"
        """The owner approved the script, which has not started to run."""

        RUNNING = "running", "Running"
        """A Celery worker is running the script."""

        DONE = "done", "Done"
        """The script ran successfully, and can no longer be changed."""

        FAILED = "failed", "Failed"
        """The script failed.

        It can be rewritten, and must then be approved again.
        """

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

    #: The column of the ``database`` foreign key, which Django creates. Declared here for type checkers.
    database_id: int

    @property
    def file_name(self) -> str:
        """The name of the script's file in the app's repository, e.g. ``001-create-appointments.sql``."""
        words = self.name.replace("_", "-")
        return f"{self.number:03d}-{words}.sql"

    def __str__(self) -> str:
        """Return the names of the Database and the script file, e.g. ``clinic 001-create-appointments.sql``."""
        return f"{self.database.name} {self.file_name}"


__all__ = ["DatabaseScript"]
