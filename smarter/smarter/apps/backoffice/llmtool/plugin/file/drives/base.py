"""
The base class of every cloud drive of a FileLibraryPlugin: its http client, Secrets, listing walk and streaming.

A FileLibraryPlugin whose source is a cloud drive (ADR-040, rule 6), e.g. ``dropbox``, ``oneDrive`` or ``googleDrive``,
reads one folder of the drive, and its subfolders. Each drive is a :class:`CloudDrive` subclass, in a module of its own,
registered in :data:`smarter.apps.backoffice.llmtool.plugin.file.drives.CLOUD_DRIVES` by its source. Adding a drive is
that module, its registration, its source in
:class:`~smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum.FileLibrarySourceType` and its
manifest model. A drive does three things:

- **lists** the folder's files, as :class:`~smarter.apps.core.infrastructure.services.remote_storage.RemoteFile` rows
  whose ``key`` is the file's path inside the folder, e.g. ``week-1/slides.pdf``, whose ``id`` is the drive's own id of
  the file, and whose ``content_type`` is the type that the drive reports. A drive that lists one folder at a time
  implements :meth:`CloudDrive.children`, and :meth:`CloudDrive.walk` visits the subfolders, up to
  :data:`~smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const.MAX_DRIVE_FOLDERS` folders and
  :data:`~smarter.apps.core.infrastructure.services.remote_storage.MAX_REMOTE_FILES` files.
- **opens** a file, by its id: either with a temporary url, to which the link redirects the browser
  (:meth:`CloudDrive.download_url`, e.g. Dropbox), or by streaming its bytes through Smarter (:meth:`CloudDrive.stream`,
  e.g. OneDrive and Google Drive), as a
  :class:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.StreamedFile` of at most
  :data:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.MAX_STREAMED_FILE_BYTES`.
- **signs in**, with OAuth tokens (:mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.oauth`) or a service
  account's key, read from Smarter Secrets of the plugin's owner by :meth:`CloudDrive.owner_secret`.

Everything a drive needs to do that is on :class:`CloudDrive`, so a new drive is a subclass and nothing else. Its errors
are in :mod:`~smarter.apps.backoffice.llmtool.plugin.file.drives.exceptions`. Every request goes through
:meth:`CloudDrive.http_client`, a synchronous httpx2 client that follows no redirect, to the drives' fixed https
endpoints. Tests replace that method to fake every request. No token, key, download url or client secret is ever logged,
nor put in an error's message.
"""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import TYPE_CHECKING, ClassVar, Optional

import httpx2

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const import (
    MAX_DRIVE_FOLDERS,
)
from smarter.apps.core.infrastructure.services.remote_storage import (
    MAX_REMOTE_FILES,
    RemoteFile,
)
from smarter.apps.core.secret.utils import usable_secret_value
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .exceptions import SmarterCloudDriveError, SmarterCloudDriveFileTooLargeError
from .streaming import MAX_STREAMED_FILE_BYTES, StreamedFile

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary

    from .oauth import DriveOAuthEndpoints

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class CloudDrive(ABC):
    """
    One folder of a cloud drive, which a FileLibraryPlugin lists and opens files from.

    :param plugin_data: The plugin's configuration, whose ``source`` is this drive's.
    """

    USER_AGENT: ClassVar[str] = "Smarter FileLibraryPlugin (+https://smarter.sh)"
    """The User-Agent of every request to a cloud drive."""

    HTTP_TIMEOUT: ClassVar[float] = 30.0
    """Seconds to wait for a cloud drive, for each request, and between two chunks of a streamed file."""

    INLINE_CONTENT_TYPES: ClassVar[tuple[str, ...]] = ("application/pdf", "text/plain")
    """Content types, besides images, audio and video, that the browser shows rather than saves."""

    INLINE_CONTENT_FAMILIES: ClassVar[tuple[str, ...]] = ("image", "audio", "video")
    """The families of content types that the browser shows rather than saves, but for :attr:`ACTIVE_CONTENT_TYPES`."""

    ACTIVE_CONTENT_TYPES: ClassVar[tuple[str, ...]] = ("image/svg+xml",)
    """Content types of a family that is shown inline, which can run scripts, so they are saved instead."""

    source: ClassVar[str]
    """The plugin's ``source`` that this drive reads, one of :class:`FileLibrarySourceType`."""

    streams_files: ClassVar[bool] = False
    """Whether the plugin's link streams the drive's files through Smarter, rather than redirect to them."""

    authorizes_with_oauth: ClassVar[bool] = False
    """
    Whether a person authorizes the plugin with OAuth, in the web console, through the operator's OAuth app.

    Such a drive returns its provider's endpoints from :meth:`oauth_endpoints`.
    """

    @classmethod
    def oauth_endpoints(cls, plugin_data: "PluginDataFileLibrary") -> Optional["DriveOAuthEndpoints"]:
        """
        Return the provider's fixed OAuth endpoints and scopes, for a drive that signs in with OAuth.

        :param plugin_data: The plugin's configuration, e.g. for its Microsoft tenant.
        :returns: The endpoints, or None for a drive that doesn't sign in with OAuth.
        """
        return None

    name: ClassVar[str]
    """The drive's name, for messages, e.g. ``Dropbox``."""

    listing_help: ClassVar[str] = ""
    """What to log, with the error, when the folder can't be listed: what the operator can check or do."""

    def __init__(self, plugin_data: "PluginDataFileLibrary"):
        self.plugin_data = plugin_data

    @classmethod
    def http_client(cls) -> httpx2.Client:
        """
        Return the http client of the cloud drives.

        It follows no redirect: a drive that redirects a download is followed by its own code, to https only, without
        the bearer token. Tests replace this method to fake every request.

        :returns: An httpx2 client, which the caller closes.
        """
        timeout = httpx2.Timeout(cls.HTTP_TIMEOUT)
        headers = {"User-Agent": cls.USER_AGENT}
        client = httpx2.Client(headers=headers, timeout=timeout, follow_redirects=False)
        return client

    @staticmethod
    def require_https(url: str) -> str:
        """
        Refuse a url that a drive gave Smarter, e.g. the next page of a listing, unless it is https.

        :param url: The url.
        :returns: The url.
        :raises SmarterCloudDriveError: If it isn't https.
        """
        if not url.startswith("https://"):
            raise SmarterCloudDriveError("The drive answered with a url that isn't https.")
        return url

    def owner_secret(self, name: str, what: str) -> str:
        """
        Return the value of a Secret that the plugin's manifest names, which the plugin's owner may use.

        :param name: The Secret's name, from the manifest.
        :param what: What it holds, for the error, e.g. ``client secret``.
        :returns: The value.
        :raises SmarterCloudDriveError: If the Secret is missing, or the owner may not use it.
        """
        plugin = self.plugin_data.plugin
        owner = plugin.user_profile.user
        value = usable_secret_value(name, owner)
        if value is None:
            raise SmarterCloudDriveError(
                f"plugin {plugin.name} can't read its {what}: the Secret {name} is missing or not readable."
            )
        return value

    @staticmethod
    def parse_time(value: Optional[str]) -> datetime:
        """
        Read a time that a drive reports, in ISO 8601, e.g. ``2026-01-05T12:00:00Z``.

        :param value: The time, or None.
        :returns: The time, or the start of 1970 if the drive gave none, or one that can't be read.
        """
        epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
        if not value:
            return epoch
        # Python reads a trailing Z, which means UTC, since 3.11; a drive may also send fractions of a second.
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return epoch
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    @staticmethod
    def response_json(response: httpx2.Response, operation: str) -> dict:
        """
        Return a drive's JSON answer to a request, or raise an error that names only the operation and the status.

        A drive's error body can quote paths and names, so it is never put in the message.

        :param response: The response.
        :param operation: What the request did, e.g. ``list the folder``.
        :returns: The answer.
        :raises SmarterCloudDriveError: If the drive refused, or didn't answer with a JSON object.
        """
        if response.status_code == 401:
            raise SmarterCloudDriveError(f"The drive refused the credentials to {operation} (HTTP 401).")
        if response.status_code != 200:
            raise SmarterCloudDriveError(f"The drive could not {operation}: HTTP {response.status_code}.")
        try:
            body = response.json()
        except ValueError as e:
            raise SmarterCloudDriveError(f"The drive's answer to {operation} isn't JSON.") from e
        if not isinstance(body, dict):
            raise SmarterCloudDriveError(f"The drive's answer to {operation} isn't a JSON object.")
        return body

    @classmethod
    def content_disposition_type(cls, content_type: str) -> str:
        """
        Return whether the browser shows a streamed file, ``inline``, or saves it, ``attachment``.

        Files that Smarter streams come from its own domain, so only types that can't run a script are shown: images
        other than SVG, audio, video, PDF and plain text. Anything else, e.g. HTML, is saved.

        :param content_type: The file's content type.
        :returns: ``inline`` or ``attachment``.
        """
        if content_type in cls.ACTIVE_CONTENT_TYPES:
            return "attachment"
        if content_type in cls.INLINE_CONTENT_TYPES:
            return "inline"
        # A content type is "<family>/<subtype>", e.g. "image/png": split("/", 1)[0] is the family, "image".
        family = content_type.split("/", 1)[0]
        if family in cls.INLINE_CONTENT_FAMILIES:
            return "inline"
        return "attachment"

    @staticmethod
    def require_streamable_size(name: str, size: Optional[int]) -> None:
        """
        Refuse a file that is too large to stream.

        The limit is :data:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.MAX_STREAMED_FILE_BYTES`.

        :param name: The file's name, for the error.
        :param size: Its size in bytes, or None if the drive doesn't say, e.g. for an export.
        :raises SmarterCloudDriveFileTooLargeError: If it is larger.
        """
        if size is None:
            return
        if size > MAX_STREAMED_FILE_BYTES:
            megabytes = MAX_STREAMED_FILE_BYTES // (1024 * 1024)
            raise SmarterCloudDriveFileTooLargeError(
                f"{name} is larger than {megabytes} MB, the most that Smarter streams. Open it in the drive instead."
            )

    @classmethod
    def open_stream(cls, client: httpx2.Client, request: httpx2.Request, name: str, content_type: str) -> StreamedFile:
        """
        Send a download request, and return its response as a :class:`StreamedFile`, open for reading.

        :param client: The http client, which the streamed file closes.
        :param request: The request.
        :param name: The file's name.
        :param content_type: Its content type.
        :returns: The streamed file.
        :raises SmarterCloudDriveError: If the drive refused, or reported a file that is too large.
        """
        response = client.send(request, stream=True)
        streamed = cls.stream_response(client, response, name, content_type)
        return streamed

    @classmethod
    def stream_response(
        cls, client: httpx2.Client, response: httpx2.Response, name: str, content_type: str
    ) -> StreamedFile:
        """
        Return the response to a download request, sent with ``stream=True``, as a :class:`StreamedFile`.

        :param client: The http client, which the streamed file closes.
        :param response: The response, whose body isn't read yet.
        :param name: The file's name.
        :param content_type: Its content type.
        :returns: The streamed file.
        :raises SmarterCloudDriveError: If the drive refused, or reported a file that is too large.
        """
        if response.status_code != 200:
            response.close()
            raise SmarterCloudDriveError(f"The drive could not download {name}: HTTP {response.status_code}.")
        size = None
        length = response.headers.get("Content-Length")
        if length and length.isdigit():
            size = int(length)
        try:
            cls.require_streamable_size(name, size)
        except SmarterCloudDriveFileTooLargeError:
            response.close()
            raise
        streamed = StreamedFile(name=name, content_type=content_type, size=size, client=client, response=response)
        return streamed

    def service_account_email(self) -> Optional[str]:
        """
        Return the email address of the service account that the drive signs in as, with which the folder is shared.

        :returns: The email address, or None for a drive that signs in with OAuth, or whose key can't be read.
        """
        return None

    @abstractmethod
    def list_files(self) -> list[RemoteFile]:
        """
        List the files of the plugin's folder and its subfolders.

        :returns: At most :data:`MAX_REMOTE_FILES` files.
        :raises SmarterCloudDriveError: If the drive can't be read.
        """

    def download_url(self, file_id: str) -> str:
        """
        Return a url that downloads a file for a few minutes, without credentials, to which the link redirects.

        :param file_id: The drive's id of the file.
        :returns: The url, which is a credential: it is never logged.
        :raises SmarterCloudDriveError: If the drive streams its files instead.
        """
        raise SmarterCloudDriveError(f"{self.name} files are streamed, not redirected to.")

    def stream(self, file_id: str) -> StreamedFile:
        """
        Open a file for streaming to the browser.

        :param file_id: The drive's id of the file.
        :returns: The file, open for reading.
        :raises SmarterCloudDriveError: If the drive redirects to its files instead.
        """
        raise SmarterCloudDriveError(f"{self.name} files are redirected to, not streamed.")

    def children(self, client: httpx2.Client, folder: str, path: str) -> tuple[list[RemoteFile], list[tuple[str, str]]]:
        """
        List one folder: its files, and its subfolders.

        A drive that lists the whole tree at once, as Dropbox does, doesn't implement it.

        :param client: The http client.
        :param folder: The drive's reference of the folder, e.g. its id.
        :param path: The folder's path inside the plugin's folder, e.g. ``week-1/``, or empty for the plugin's folder.
        :returns: The files, and each subfolder's reference and path.
        """
        raise NotImplementedError(f"{self.name} lists its whole folder at once.")

    def walk(self, root: str) -> list[RemoteFile]:
        """
        List a folder and its subfolders, one folder at a time, breadth first.

        :param root: The drive's reference of the plugin's folder.
        :returns: At most :data:`MAX_REMOTE_FILES` files.
        """
        pending: list[tuple[str, str]] = [(root, "")]
        files: list[RemoteFile] = []
        visited = 0
        with self.http_client() as client:
            while pending and len(files) < MAX_REMOTE_FILES:
                if visited >= MAX_DRIVE_FOLDERS:
                    logger.warning(
                        "plugin %s has more than %s folders: the rest are not listed.",
                        self.plugin_data.plugin.name,
                        MAX_DRIVE_FOLDERS,
                    )
                    break
                folder, path = pending.pop(0)
                visited += 1
                found, subfolders = self.children(client, folder, path)
                files.extend(found)
                pending.extend(subfolders)
        listed = files[:MAX_REMOTE_FILES]
        return listed


__all__ = ["CloudDrive"]
