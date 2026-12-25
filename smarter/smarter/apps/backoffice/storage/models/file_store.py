"""The FileStore model: an app's own private folder of files (ADR-054)."""

from django.db import models

from smarter.common.conf import smarter_settings

from .stored_data import StoredData


class FileStore(StoredData):
    """An app's own files, in a folder of the platform's private bucket that only this app's tools reach."""

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "FileStores"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="storage_filestore_unique"),
        ]

    STORAGE_FIELDS = (*StoredData.STORAGE_FIELDS, "folder")

    folder = models.CharField(
        max_length=128, unique=True, null=True, blank=True, help_text="Its folder in the private bucket."
    )

    @property
    def default_limit_mb(self) -> int:
        """The platform's default limit for an app's files, in megabytes."""
        return smarter_settings.app_storage_files_default_mb


__all__ = ["FileStore"]
