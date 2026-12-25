"""The Database model: an app's own MariaDB database (ADR-054)."""

from typing import Optional

from django.db import models

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.core.secret.models import Secret
from smarter.common.conf import smarter_settings

from .stored_data import StoredData


class Database(StoredData):
    """
    An app's own database, which Smarter creates when its manifest is applied.

    It has two logins. The app's is an SqlConnection of the owner's, which SqlPlugins name. The person's own has its
    password in a Secret of theirs. The LLM sees neither.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Databases"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="storage_database_unique"),
        ]

    STORAGE_FIELDS = (*StoredData.STORAGE_FIELDS, "database_name", "connection", "owner_password")

    database_name = models.CharField(
        max_length=64, unique=True, null=True, blank=True, help_text="The database's name on the MariaDB server."
    )
    connection = models.ForeignKey(
        SqlConnection,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="databases",
        help_text="The SqlConnection with the app's login, which may read and change rows.",
    )
    owner_password = models.ForeignKey(
        Secret,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="databases",
        help_text="The Secret with the password of the person's login, which may do anything in this database.",
    )

    #: The foreign keys' columns, which Django adds. Declared for type checkers.
    connection_id: Optional[int]
    owner_password_id: Optional[int]

    @property
    def default_limit_mb(self) -> int:
        """The platform's default limit for a database, in megabytes."""
        return smarter_settings.app_storage_database_default_mb

    @property
    def owner_username(self) -> str:
        """The person's login, or empty until the database exists."""
        if not self.database_name:
            return ""
        return f"{self.database_name}_owner"


__all__ = ["Database"]
