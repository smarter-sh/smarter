"""Enumeration classes for the FileLibraryPlugin manifest models."""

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
    """Where a FileLibraryPlugin's files are, which is also how Smarter signs in to read them."""

    S3 = "s3"
    """An S3 bucket in the operator's AWS account, read by assuming an IAM role there."""
    PLATFORM = "platform"
    """
    The platform's own bucket, read with the platform's own credentials, under :data:`PLATFORM_FILES_PREFIX` only.

    See :mod:`smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const`.
    """
