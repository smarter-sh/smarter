"""
The Database model, which represents the dedicated MariaDB database of an app (ADR-054).

The model records the location of the database and its credentials. :mod:`smarter.apps.backoffice.storage.databases`
creates and deletes the database itself.
"""

from typing import Optional

from django.db import models

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.core.secret.models import Secret
from smarter.common.conf import smarter_settings

from .stored_data import StoredData


class Database(StoredData):
    """
    The dedicated database of an app, which Smarter provisions when the manifest is applied.

    The database has two logins. The app's login can only read and modify rows. It is stored in a SqlConnection that
    belongs to the owner, and that SqlPlugins reference. The owner's login has full control of the database, and its
    password is stored in a Secret that belongs to the owner. Neither login is ever disclosed to an LLM.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Databases"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="storage_database_unique"),
        ]

    STORAGE_FIELDS = (*StoredData.STORAGE_FIELDS, "database_name", "connection", "owner_password")
    """The fields that Smarter maintains, which a manifest cannot set, including those that identify the database."""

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

    #: The columns of the foreign keys, which Django creates. Declared here for type checkers.
    connection_id: Optional[int]
    owner_password_id: Optional[int]

    @property
    def default_limit_mb(self) -> int:
        """The platform's default size limit for a database, in megabytes."""
        return smarter_settings.app_storage_database_default_mb

    @property
    def owner_username(self) -> str:
        """The owner's database login, or an empty string if the database has not been created."""
        if not self.database_name:
            return ""
        return f"{self.database_name}_owner"


__all__ = ["Database"]
