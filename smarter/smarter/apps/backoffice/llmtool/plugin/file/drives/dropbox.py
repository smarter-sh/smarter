"""
A FileLibraryPlugin's Dropbox folder (ADR-040, rule 6).

Smarter reads the folder with the access token that a person authorized
(:mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.oauth`), through Dropbox's HTTP API, version 2:

- **Listing**: ``/2/files/list_folder`` with ``recursive: true``, which lists the folder and every subfolder in one
  stream of pages, then ``/2/files/list_folder/continue`` with each page's cursor, while ``has_more`` is true, up to
  :data:`~smarter.apps.core.infrastructure.services.remote_storage.MAX_REMOTE_FILES` files. Each file's key is its
  path in the folder, as Dropbox displays it, and its id is Dropbox's, e.g. ``id:a4ayc_80_OEAAAAAAAAAXw``.
- **Opening**: ``/2/files/get_temporary_link``, a url that downloads the file for four hours, without credentials,
  to which the plugin's link redirects the browser, as it does to S3's. The url is never logged.

Dropbox reports no content type, so the file's extension decides it.
"""

from typing import TYPE_CHECKING, Optional

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum import (
    FileLibrarySourceType,
)
from smarter.apps.core.infrastructure.services.remote_storage import (
    MAX_REMOTE_FILES,
    RemoteFile,
)
from smarter.lib.typing import SmarterDictType

from .base import CloudDrive
from .exceptions import SmarterCloudDriveError
from .oauth import DriveOAuthEndpoints, current_access_token

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary

DROPBOX_AUTHORIZATION_ENDPOINT = "https://www.dropbox.com/oauth2/authorize"
"""Dropbox's authorization endpoint, where a person approves the operator's app."""

DROPBOX_TOKEN_ENDPOINT = "https://api.dropboxapi.com/oauth2/token"
"""Dropbox's token endpoint."""

DROPBOX_SCOPE = "files.metadata.read files.content.read"
"""Dropbox's scopes: list the folder, and read its files."""

DROPBOX_API = "https://api.dropboxapi.com/2"
"""The root of Dropbox's HTTP API, version 2."""

LIST_PAGE_SIZE = 2000
"""The most entries that Dropbox returns in one page of a listing, which it treats as a hint."""


def relative_key(folder: str, entry: SmarterDictType) -> Optional[str]:
    """
    Return a file's path inside the plugin's folder, as Dropbox displays it.

    Dropbox's paths are case-insensitive: ``path_lower`` is the path in lower case, which is compared with the
    folder, and ``path_display`` keeps the case of each name, which the key keeps.

    :param folder: The plugin's folder, e.g. ``/Course/Slides``, or empty for the whole Dropbox.
    :param entry: A file's entry in the listing.
    :returns: Its path inside the folder, e.g. ``week-1/intro.pdf``, or None if it is outside the folder.
    """
    path_lower = entry.get("path_lower")
    path_display = entry.get("path_display")
    if not isinstance(path_lower, str) or not isinstance(path_display, str):
        return None
    folder_prefix = f"{folder.lower()}/"
    if not path_lower.startswith(folder_prefix):
        return None
    key = path_display[len(folder_prefix) :]
    return key


class DropboxDrive(CloudDrive):
    """A folder of a Dropbox, read with OAuth tokens.

    See :mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.dropbox`.
    """

    source = FileLibrarySourceType.DROPBOX.value
    name = "Dropbox"
    listing_help = (
        "Check that the folder exists in the Dropbox of the person who authorized the plugin, and authorize it "
        "again in the web console if they revoked its access."
    )
    authorizes_with_oauth = True

    @classmethod
    def oauth_endpoints(cls, plugin_data: "PluginDataFileLibrary") -> DriveOAuthEndpoints:
        """
        Return Dropbox's OAuth endpoints, and its scopes, with an offline refresh token.

        :param plugin_data: The plugin's configuration (unused: Dropbox has one set of endpoints).
        :returns: The endpoints.
        """
        endpoints = DriveOAuthEndpoints(
            authorization_endpoint=DROPBOX_AUTHORIZATION_ENDPOINT,
            token_endpoint=DROPBOX_TOKEN_ENDPOINT,
            scope=DROPBOX_SCOPE,
            authorization_parameters={"token_access_type": "offline"},
        )
        return endpoints

    def headers(self) -> dict[str, str]:
        """
        Return the headers of a request to Dropbox's API, with the plugin's access token.

        :returns: The headers, which are never logged.
        """
        token = current_access_token(self.plugin_data)
        headers = {"Authorization": f"Bearer {token}"}
        return headers

    def remote_file(self, entry: SmarterDictType) -> Optional[RemoteFile]:
        """
        Return the file that an entry of the listing describes.

        :param entry: An entry, with its ``.tag``: ``file``, ``folder`` or ``deleted``.
        :returns: The file, or None for a folder, or an entry that Smarter can't read.
        """
        if entry.get(".tag") != "file":
            return None
        key = relative_key(self.plugin_data.folder, entry)
        file_id = entry.get("id")
        if not key or not isinstance(file_id, str):
            return None
        size = entry.get("size")
        if not isinstance(size, int):
            size = 0
        remote_file = RemoteFile(
            key=key,
            size=size,
            last_modified=self.parse_time(entry.get("server_modified")),
            id=file_id,
        )
        return remote_file

    def list_files(self) -> list[RemoteFile]:
        """
        List the plugin's folder and its subfolders, in one recursive listing.

        :returns: At most :data:`MAX_REMOTE_FILES` files.
        :raises SmarterCloudDriveError: If Dropbox refuses, e.g. the folder doesn't exist, or the token was revoked.
        """
        headers = self.headers()
        files: list[RemoteFile] = []
        body = {"path": self.plugin_data.folder, "recursive": True, "limit": LIST_PAGE_SIZE}
        url = f"{DROPBOX_API}/files/list_folder"
        with self.http_client() as client:
            while len(files) < MAX_REMOTE_FILES:
                response = client.post(url, json=body, headers=headers)
                page = self.response_json(response, "list the Dropbox folder")
                entries = page.get("entries")
                if not isinstance(entries, list):
                    raise SmarterCloudDriveError("Dropbox's listing has no entries.")
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    remote_file = self.remote_file(entry)
                    if remote_file is not None:
                        files.append(remote_file)
                cursor = page.get("cursor")
                if not page.get("has_more") or not isinstance(cursor, str):
                    break
                url = f"{DROPBOX_API}/files/list_folder/continue"
                body = {"cursor": cursor}
        listed = files[:MAX_REMOTE_FILES]
        return listed

    def download_url(self, file_id: str) -> str:
        """
        Return Dropbox's temporary link to a file, which works for four hours without credentials.

        :param file_id: Dropbox's id of the file.
        :returns: The url, which is never logged.
        :raises SmarterCloudDriveError: If Dropbox refuses, e.g. the file was deleted.
        """
        headers = self.headers()
        url = f"{DROPBOX_API}/files/get_temporary_link"
        with self.http_client() as client:
            response = client.post(url, json={"path": file_id}, headers=headers)
        answer = self.response_json(response, "make a temporary link to the file")
        link = answer.get("link")
        if not isinstance(link, str):
            raise SmarterCloudDriveError("Dropbox answered without a temporary link.")
        secure_link = self.require_https(link)
        return secure_link


__all__ = ["DropboxDrive"]
