"""
A FileLibraryPlugin's OneDrive folder (ADR-040, rule 6).

Smarter reads the folder with the access token that a person authorized through Microsoft's identity platform
(:mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.oauth`), through Microsoft Graph, version 1.0:

- **The drive** is the authorizing person's own OneDrive, ``/me/drive``, or, when the manifest names ``driveId``, that
  drive, e.g. a SharePoint document library, ``/drives/<driveId>``.
- **The folder** is a path, ``/root:/Course/Slides:``, the drive item ``itemId``, ``/items/<itemId>``, or the drive's
  root.
- **Listing**: each folder's ``/children``, page after page by ``@odata.nextLink``, then each subfolder's, breadth
  first (:meth:`~smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive.walk`). A file's content type is the
  ``mimeType`` that OneDrive reports.
- **Opening**: Smarter reads the file's size and type from ``/items/<id>``, refuses one over
  :data:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.MAX_STREAMED_FILE_BYTES`, then
  streams its bytes from ``/items/<id>/content`` with the bearer token. Graph may answer that request with a redirect
  to a download url, which Smarter follows itself, to https only and without the token. Microsoft retires its
  pre-authenticated download urls on 2027-04-01, after which ``/content`` needs the token, which never reaches the
  browser.
"""

from typing import TYPE_CHECKING, Optional
from urllib.parse import quote

import httpx2

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum import (
    FileLibrarySourceType,
)
from smarter.apps.core.infrastructure.services.remote_storage import RemoteFile
from smarter.lib.typing import SmarterDictType

from .base import CloudDrive
from .exceptions import SmarterCloudDriveError
from .oauth import DriveOAuthEndpoints, current_access_token
from .streaming import StreamedFile

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary

MICROSOFT_LOGIN = "https://login.microsoftonline.com"
"""The root of Microsoft's identity platform, whose endpoints are under the tenant, e.g. /common/oauth2/v2.0/token."""

MICROSOFT_SCOPE = "Files.Read.All offline_access"
"""Microsoft Graph's scopes: read every file that the person may read, and a refresh token."""

GRAPH_API = "https://graph.microsoft.com/v1.0"
"""The root of Microsoft Graph, version 1.0."""

CHILDREN_QUERY = "?$top=200&$select=id,name,size,file,folder,lastModifiedDateTime"
"""The query of a folder's children: pages of 200, with only the fields that Smarter reads."""

REDIRECT_STATUSES = (301, 302, 303, 307, 308)
"""The statuses of a redirect, which Graph may answer a download with."""

DEFAULT_CONTENT_TYPE = "application/octet-stream"
"""The content type of a file whose type OneDrive doesn't report."""


class OneDriveDrive(CloudDrive):
    """A folder of a OneDrive, read with OAuth tokens.

    See :mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.onedrive`.
    """

    source = FileLibrarySourceType.ONE_DRIVE.value
    name = "OneDrive"
    listing_help = (
        "Check that the folder exists, and that the person who authorized the plugin may read it, and authorize it "
        "again in the web console if they revoked its access."
    )
    streams_files = True
    authorizes_with_oauth = True

    @classmethod
    def oauth_endpoints(cls, plugin_data: "PluginDataFileLibrary") -> DriveOAuthEndpoints:
        """
        Return the OAuth endpoints of the plugin's Microsoft tenant, and Graph's scopes.

        :param plugin_data: The plugin's configuration, whose ``tenant`` is e.g. ``common``.
        :returns: The endpoints.
        """
        tenant = plugin_data.tenant or "common"
        endpoints = DriveOAuthEndpoints(
            authorization_endpoint=f"{MICROSOFT_LOGIN}/{tenant}/oauth2/v2.0/authorize",
            token_endpoint=f"{MICROSOFT_LOGIN}/{tenant}/oauth2/v2.0/token",
            scope=MICROSOFT_SCOPE,
            authorization_parameters={"response_mode": "query"},
            refresh_with_scope=True,
        )
        return endpoints

    _token: Optional[str] = None

    def headers(self) -> dict[str, str]:
        """
        Return the headers of a request to Microsoft Graph, with the plugin's access token.

        The token is read once for each listing or download.

        :returns: The headers, which are never logged.
        """
        if self._token is None:
            self._token = current_access_token(self.plugin_data)
        headers = {"Authorization": f"Bearer {self._token}"}
        return headers

    @property
    def drive_url(self) -> str:
        """Return the drive's url: the person's own OneDrive, or the manifest's ``driveId``."""
        drive_id = self.plugin_data.drive_id
        if drive_id:
            return f"{GRAPH_API}/drives/{quote(drive_id, safe='!')}"
        return f"{GRAPH_API}/me/drive"

    def item_url(self, item_id: str) -> str:
        """
        Return the url of one of the drive's items.

        :param item_id: The item's id.
        :returns: e.g. ``https://graph.microsoft.com/v1.0/me/drive/items/01BYE5RZ...``.
        """
        url = f"{self.drive_url}/items/{quote(item_id, safe='!')}"
        return url

    @property
    def root_url(self) -> str:
        """Return the url of the plugin's folder: its item, its path, or the drive's root."""
        plugin_data = self.plugin_data
        if plugin_data.item_id:
            return self.item_url(plugin_data.item_id)
        if plugin_data.folder:
            # a path is addressed as root:/<path>: , with each name of the path url-encoded.
            path = quote(plugin_data.folder)
            return f"{self.drive_url}/root:{path}:"
        return f"{self.drive_url}/root"

    def list_files(self) -> list[RemoteFile]:
        """
        List the plugin's folder and its subfolders, one folder at a time.

        :returns: At most :data:`MAX_REMOTE_FILES` files.
        :raises SmarterCloudDriveError: If Graph refuses, e.g. the folder doesn't exist, or the token was revoked.
        """
        files = self.walk(self.root_url)
        return files

    def remote_file(self, item: SmarterDictType, path: str) -> Optional[RemoteFile]:
        """
        Return the file that one of a folder's children describes.

        :param item: The child.
        :param path: The folder's path inside the plugin's folder.
        :returns: The file, or None if the child isn't a file, e.g. a folder or a OneNote notebook.
        """
        details = item.get("file")
        name = item.get("name")
        item_id = item.get("id")
        if not isinstance(details, dict) or not isinstance(name, str) or not isinstance(item_id, str):
            return None
        content_type = details.get("mimeType")
        if not isinstance(content_type, str):
            content_type = None
        size = item.get("size")
        if not isinstance(size, int):
            size = 0
        remote_file = RemoteFile(
            key=f"{path}{name}",
            size=size,
            last_modified=self.parse_time(item.get("lastModifiedDateTime")),
            id=item_id,
            content_type=content_type,
        )
        return remote_file

    def children(self, client: httpx2.Client, folder: str, path: str) -> tuple[list[RemoteFile], list[tuple[str, str]]]:
        """
        List one folder's children, every page of them.

        :param client: The http client.
        :param folder: The folder's url.
        :param path: The folder's path inside the plugin's folder, e.g. ``week-1/``.
        :returns: The files, and each subfolder's url and path.
        """
        files: list[RemoteFile] = []
        subfolders: list[tuple[str, str]] = []
        url: Optional[str] = f"{folder}/children{CHILDREN_QUERY}"
        while url:
            response = client.get(url, headers=self.headers())
            page = self.response_json(response, "list the OneDrive folder")
            items = page.get("value")
            if not isinstance(items, list):
                raise SmarterCloudDriveError("OneDrive's listing has no value.")
            for item in items:
                if not isinstance(item, dict):
                    continue
                if isinstance(item.get("folder"), dict) and isinstance(item.get("id"), str):
                    subfolder = (self.item_url(item["id"]), f"{path}{item.get('name')}/")
                    subfolders.append(subfolder)
                    continue
                remote_file = self.remote_file(item, path)
                if remote_file is not None:
                    files.append(remote_file)
            url = self.next_page(page)
        return files, subfolders

    @staticmethod
    def next_page(page: SmarterDictType) -> Optional[str]:
        """
        Return the url of a listing's next page, which must be Graph's own.

        :param page: The page.
        :returns: The url, or None on the last page.
        :raises SmarterCloudDriveError: If the url isn't Graph's.
        """
        next_link = page.get("@odata.nextLink")
        if not isinstance(next_link, str):
            return None
        if not next_link.startswith(f"{GRAPH_API}/"):
            raise SmarterCloudDriveError("OneDrive's next page isn't on Microsoft Graph.")
        return next_link

    def stream(self, file_id: str) -> StreamedFile:
        """
        Open a file for streaming, with its name, content type and size from OneDrive.

        :param file_id: OneDrive's id of the file.
        :returns: The file, open for reading.
        :raises SmarterCloudDriveFileTooLargeError: If it is larger than
            :data:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.MAX_STREAMED_FILE_BYTES`.
        :raises SmarterCloudDriveError: If Graph refuses, e.g. the file was deleted.
        """
        client = self.http_client()
        try:
            streamed = self.open(client, file_id)
        except Exception:
            client.close()
            raise
        return streamed

    def open(self, client: httpx2.Client, file_id: str) -> StreamedFile:
        """
        Read a file's details, then send the request for its content.

        :param client: The http client, which the streamed file closes.
        :param file_id: OneDrive's id of the file.
        :returns: The file, open for reading.
        """
        item_url = self.item_url(file_id)
        response = client.get(f"{item_url}?$select=id,name,size,file", headers=self.headers())
        item = self.response_json(response, "read the file's details")
        name = item.get("name") if isinstance(item.get("name"), str) else file_id
        details = item.get("file")
        content_type = DEFAULT_CONTENT_TYPE
        if isinstance(details, dict) and isinstance(details.get("mimeType"), str):
            content_type = details["mimeType"]
        size = item.get("size") if isinstance(item.get("size"), int) else None
        self.require_streamable_size(str(name), size)
        request = client.build_request("GET", f"{item_url}/content", headers=self.headers())
        # stream=True reads only the status and headers: the body is read by the streamed file, chunk by chunk.
        response = client.send(request, stream=True)
        if response.status_code not in REDIRECT_STATUSES:
            streamed = self.stream_response(client, response, str(name), content_type)
            return streamed
        location = response.headers.get("Location", "")
        response.close()
        # the download url carries its own credential: the bearer token isn't sent to it.
        request = client.build_request("GET", self.require_https(location))
        streamed = self.open_stream(client, request, str(name), content_type)
        return streamed


__all__ = ["OneDriveDrive"]
