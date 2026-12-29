"""
The FileStore model, which represents the private file storage of an app (ADR-054).

The model records the folder that holds the files. :mod:`smarter.apps.backoffice.storage.files` reads and writes the
files themselves.
"""

from django.db import models

from smarter.common.conf import smarter_settings

from .stored_data import StoredData


class FileStore(StoredData):
    """
    The private file storage of an app.

    The files are stored in a dedicated folder of the platform's private bucket, and the app accesses them through
    FileLibraryPlugins.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "FileStores"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="storage_filestore_unique"),
        ]

    STORAGE_FIELDS = (*StoredData.STORAGE_FIELDS, "folder")
    """The fields that Smarter maintains, which a manifest cannot set, including the folder."""

    folder = models.CharField(
        max_length=128, unique=True, null=True, blank=True, help_text="Its folder in the private bucket."
    )

    @property
    def default_limit_mb(self) -> int:
        """The platform's default size limit for a FileStore, in megabytes."""
        return smarter_settings.app_storage_files_default_mb


__all__ = ["FileStore"]
