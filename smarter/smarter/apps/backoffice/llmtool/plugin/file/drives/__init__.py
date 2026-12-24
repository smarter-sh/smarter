"""
The cloud drives of a FileLibraryPlugin: folders of a drive, which it lists and opens files from (ADR-040, rule 6).

Each drive is a :class:`~smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive` subclass in a module of its
own, e.g. :mod:`.dropbox`, :mod:`.onedrive` and :mod:`.google_drive`, registered here in :data:`CLOUD_DRIVES` by the
plugin's ``source``. The class says how the drive signs in (OAuth, through :mod:`.oauth`, or its own way, e.g. a
service account) and whether a link redirects to the file or streams it. :mod:`.base` holds what every drive shares.

Adding a drive is a new module with its ``CloudDrive``, its entry in :data:`CLOUD_DRIVES`, its value of
:class:`~smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum.FileLibrarySourceType`, and its
manifest model in :mod:`~smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec`.

.. code-block:: python

    from smarter.apps.backoffice.llmtool.plugin.file.drives import cloud_drive

    drive = cloud_drive(plugin_data)
    files = drive.list_files()
"""

from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary

from .base import CloudDrive
from .dropbox import DropboxDrive
from .exceptions import (
    SmarterCloudDriveError,
    SmarterCloudDriveFileTooLargeError,
    SmarterCloudDriveOAuthError,
)
from .google_drive import GoogleDrive
from .onedrive import OneDriveDrive
from .streaming import StreamedFile

CLOUD_DRIVES: dict[str, type[CloudDrive]] = {
    DropboxDrive.source: DropboxDrive,
    OneDriveDrive.source: OneDriveDrive,
    GoogleDrive.source: GoogleDrive,
}
"""Every cloud drive's class, by the plugin's ``source`` that it reads."""


def cloud_drive(plugin_data: PluginDataFileLibrary) -> CloudDrive:
    """
    Return the cloud drive that a plugin reads.

    :param plugin_data: The plugin's configuration.
    :returns: Its drive.
    :raises SmarterCloudDriveError: If its source isn't a cloud drive.
    """
    drive_class = CLOUD_DRIVES.get(plugin_data.source)
    if drive_class is None:
        raise SmarterCloudDriveError(f"{plugin_data.source} is not a cloud drive.")
    drive = drive_class(plugin_data)
    return drive


__all__ = [
    "CLOUD_DRIVES",
    "CloudDrive",
    "SmarterCloudDriveError",
    "SmarterCloudDriveFileTooLargeError",
    "SmarterCloudDriveOAuthError",
    "StreamedFile",
    "cloud_drive",
]
