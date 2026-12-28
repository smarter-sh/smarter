"""
The values that fields of a FileLibraryPlugin manifest can have.

- :class:`FileLibrarySelection`: which of the matching files are shown;
- :class:`FileLibrarySourceType`: where the files are;
- :class:`FileLibraryAccess`: what the plugin does with the files of a FileStore.
"""

from smarter.common.enum import SmarterEnumAbstract


class FileLibrarySelection(SmarterEnumAbstract):
    """
    How a FileLibraryPlugin chooses which of the matching files to show.

    The counts are those of the plugin's own events: a file is shown when a tool call returns it, and opened when
    somebody follows its link. See :class:`smarter.apps.backoffice.prompt.models.FileEvent`.
    """

    RANDOM = "random"
    """Any of the matching files, at random."""
    NEWEST = "newest"
    """The files written most recently."""
    OLDEST = "oldest"
    """The files written longest ago."""
    MOST_SHOWN = "mostShown"
    """The files shown most often."""
    LEAST_SHOWN = "leastShown"
    """The files shown least often, so that every file is seen in turn."""
    RECENTLY_OPENED = "recentlyOpened"
    """The files opened most recently."""
    MOST_OPENED = "mostOpened"
    """The files opened most often: the most popular."""


class FileLibrarySourceType(SmarterEnumAbstract):
    """
    Where a FileLibraryPlugin's files are, which is also how Smarter signs in to read them.

    A cloud drive's source is also the key of its :class:`~smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive`
    in :data:`smarter.apps.backoffice.llmtool.plugin.file.drives.CLOUD_DRIVES`, which says how it signs in and opens files.
    """

    S3 = "s3"
    """An S3 bucket in the operator's AWS account, read by assuming an IAM role there."""
    PLATFORM = "platform"
    """
    The platform's own bucket, read with the platform's own credentials, under :data:`PLATFORM_FILES_PREFIX` only.

    See :mod:`smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const`.
    """
    DROPBOX = "dropbox"
    """A folder of a Dropbox, read with OAuth tokens that a person with access to it authorized."""
    ONE_DRIVE = "oneDrive"
    """A folder of a OneDrive or SharePoint drive, read with OAuth tokens from Microsoft's identity platform."""
    GOOGLE_DRIVE = "googleDrive"
    """A folder of a Google Drive, shared with a service account, whose JSON key is in a Smarter Secret."""
    FILE_STORE = "fileStore"
    """An app's own FileStore, which the plugin reads, writes to or deletes from (ADR-054)."""


class FileLibraryAccess(SmarterEnumAbstract):
    """
    What a FileLibraryPlugin does with the files of a FileStore.

    Each plugin does one of them, so that an LLMClient can let one run at once, and require an approver for another.
    """

    READ = "read"
    """It finds files, and links to them."""
    WRITE = "write"
    """It saves a file, in place of the one that has its path, if any."""
    DELETE = "delete"
    """It deletes a file."""
