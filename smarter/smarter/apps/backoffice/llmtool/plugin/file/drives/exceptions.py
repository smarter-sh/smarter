"""
The errors of the cloud drives of a FileLibraryPlugin.

Every error of a drive is a :class:`SmarterCloudDriveError`, which the plugin catches when it lists the files, so that
a drive that can't be read returns no files rather than failing the chat, and which the ``/files/<token>/`` view
answers with a 502. Two kinds are told apart: :class:`SmarterCloudDriveOAuthError`, for a drive that signs in with
OAuth and isn't, or can't be, authorized, which is also a
:class:`~smarter.apps.core.secret.oauth.SmarterOAuthError` so that the shared OAuth helpers raise it; and
:class:`SmarterCloudDriveFileTooLargeError`, for a file too large to stream, which the view answers with a 413.

An error's message names the operation and the HTTP status, never a token, a key, a url or a drive's error body.
"""

from smarter.apps.core.secret.oauth import SmarterOAuthError
from smarter.common.exceptions import SmarterException


class SmarterCloudDriveError(SmarterException):
    """A cloud drive refused a request, answered one that Smarter can't read, or isn't configured."""

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter FileLibraryPlugin cloud drive error"


class SmarterCloudDriveOAuthError(SmarterCloudDriveError, SmarterOAuthError):
    """
    Raised when a plugin's OAuth authorization of a cloud drive is missing, or fails.

    It can fail when it starts, completes or is refreshed.
    """

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter FileLibraryPlugin OAuth error"


class SmarterCloudDriveFileTooLargeError(SmarterCloudDriveError):
    """
    A file is larger than the most that Smarter streams.

    See :data:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.MAX_STREAMED_FILE_BYTES`.
    """

    @property
    def get_formatted_err_message(self):
        """Return the heading of this error's message."""
        return "Smarter FileLibraryPlugin file too large"


__all__ = ["SmarterCloudDriveError", "SmarterCloudDriveFileTooLargeError", "SmarterCloudDriveOAuthError"]
