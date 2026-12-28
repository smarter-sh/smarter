"""
A FileLibraryPlugin's Google Drive folder, read as a service account (ADR-040, rule 6).

Smarter signs in as a Google Cloud service account, not with a person's OAuth consent: the operator shares the folder
with the service account's email, and keeps its JSON key in a Smarter Secret that the manifest names. A person's
consent to ``drive.readonly`` would need Google's verification and a CASA security assessment, and an unverified app in
testing mode gets refresh tokens that expire after seven days.

- **Signing in**: Smarter signs a JSON Web Token with the key's private key (RS256), asserting the service account's
  email and the scope ``https://www.googleapis.com/auth/drive.readonly``, and exchanges it at Google's token endpoint
  for an access token of an hour (RFC 7523). The endpoint is Google's own, whatever the key file says.
- **Listing**: the Drive API's ``files.list``, with ``q`` set to ``'<folderId>' in parents and trashed = false``,
  page after page, then each subfolder's, breadth first. Shortcuts, forms and other Google types that can't be
  downloaded are left out.
- **Opening**: Smarter reads the file's details with ``files.get``, refuses one over
  :data:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.MAX_STREAMED_FILE_BYTES`, and
  streams ``files.get?alt=media``. A Google Doc, Slides or Drawing is exported to PDF, and a Google Sheet to Excel's
  ``.xlsx``, which keeps its sheets and formulas, with ``files.export``. Their keys end with that extension, e.g.
  ``handouts/Syllabus.pdf``, so that the filters and the reader see the type of the file that opens.

Content types are those that Google reports, or the export's.
"""

import json
import time
from typing import Optional
from urllib.parse import quote

import httpx2
import jwt
from mcp.shared.auth import OAuthToken
from pydantic import BaseModel, ConfigDict, ValidationError

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum import (
    FileLibrarySourceType,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec import (
    GOOGLE_FOLDER_ID_PATTERN,
)
from smarter.apps.core.infrastructure.services.remote_storage import RemoteFile
from smarter.apps.core.secret.oauth import SmarterOAuthError, token_from_response
from smarter.lib.typing import SmarterDictType

from .base import CloudDrive
from .exceptions import SmarterCloudDriveError
from .streaming import StreamedFile

GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
"""Google's token endpoint, which signs a service account in."""

GOOGLE_DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
"""Read the files that are shared with the service account."""

DRIVE_FILES_API = "https://www.googleapis.com/drive/v3/files"
"""The Drive API's files, version 3."""

JWT_BEARER_GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"
"""The grant type of a token request with a signed JSON Web Token (RFC 7523)."""

ASSERTION_SECONDS = 3600
"""How long the signed assertion is valid: an hour, the most that Google accepts."""

FOLDER_TYPE = "application/vnd.google-apps.folder"
"""The content type of a Google Drive folder."""

GOOGLE_TYPE_PREFIX = "application/vnd.google-apps."
"""The start of the content types of Google's own formats, which have no bytes to download."""

PDF = "application/pdf"
"""The content type of a PDF."""

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
"""The content type of an Excel workbook."""

EXPORTS: dict[str, tuple[str, str]] = {
    "application/vnd.google-apps.document": (PDF, "pdf"),
    "application/vnd.google-apps.presentation": (PDF, "pdf"),
    "application/vnd.google-apps.drawing": (PDF, "pdf"),
    "application/vnd.google-apps.spreadsheet": (XLSX, "xlsx"),
}
"""
The Google formats that Smarter exports, by their content type: the export's content type, and its extension.

Docs, Slides and Drawings become PDF, which every browser shows. Sheets become ``.xlsx``, which keeps every sheet and
its formulas, where a PDF would print only what fits on pages.
"""

LIST_FIELDS = "nextPageToken, files(id, name, mimeType, size, modifiedTime)"
"""The fields of a listing that Smarter reads."""


class ServiceAccountKey(BaseModel):
    """The fields of a Google service account's JSON key that Smarter uses.

    The key's other fields are ignored.
    """

    model_config = ConfigDict(extra="ignore")

    client_email: str
    private_key: str
    private_key_id: Optional[str] = None


def export_of(content_type: str) -> Optional[tuple[str, str]]:
    """
    Return how a Google format is exported.

    :param content_type: The file's content type.
    :returns: The export's content type and extension, or None if the file isn't exported.
    """
    export = EXPORTS.get(content_type)
    return export


class GoogleDrive(CloudDrive):
    """
    A folder of a Google Drive, read as a service account.

    See :mod:`smarter.apps.backoffice.llmtool.plugin.file.drives.google_drive`.
    """

    source = FileLibrarySourceType.GOOGLE_DRIVE.value
    name = "Google Drive"
    streams_files = True
    listing_help = (
        "Share the folder with the service account's email address, which the plugin's status shows, as a Viewer, "
        "and check that the folder id is the last part of the folder's url."
    )

    _token: Optional[str] = None

    def service_account_key(self) -> ServiceAccountKey:
        """
        Read the service account's JSON key from the Secret that the manifest names.

        :returns: The key.
        :raises SmarterCloudDriveError: If the Secret is missing, or isn't a service account's key.
        """
        secret_name = self.plugin_data.service_account_key_secret_name
        value = self.owner_secret(secret_name, "service account key")
        try:
            document = json.loads(value)
            key = ServiceAccountKey.model_validate(document)
        except (ValueError, ValidationError) as e:
            # the error could quote the key, so only its type is added.
            raise SmarterCloudDriveError(
                f"The Secret {secret_name} isn't a Google service account's JSON key ({type(e).__name__})."
            ) from e
        return key

    def service_account_email(self) -> Optional[str]:
        """
        Return the email of the service account, with which the operator shares the folder.

        :returns: The email, or None if its key can't be read.
        """
        try:
            key = self.service_account_key()
        except SmarterCloudDriveError:
            return None
        return key.client_email

    def assertion(self, key: ServiceAccountKey) -> str:
        """
        Sign the JSON Web Token that asks Google for an access token (RFC 7523).

        :param key: The service account's key.
        :returns: The signed token, which is a credential for an hour: it is never logged.
        :raises SmarterCloudDriveError: If the private key can't sign.
        """
        now = int(time.time())
        claims = {
            "iss": key.client_email,
            "scope": GOOGLE_DRIVE_SCOPE,
            "aud": GOOGLE_TOKEN_ENDPOINT,
            "iat": now,
            "exp": now + ASSERTION_SECONDS,
        }
        headers = {}
        if key.private_key_id:
            headers["kid"] = key.private_key_id
        try:
            signed = jwt.encode(claims, key.private_key, algorithm="RS256", headers=headers)
        except (ValueError, TypeError, jwt.PyJWTError) as e:
            raise SmarterCloudDriveError(f"The service account's private key can't sign ({type(e).__name__}).") from e
        return signed

    def headers(self) -> dict[str, str]:
        """
        Return the headers of a request to the Drive API, with an access token of the service account.

        The token is asked for once for each listing or download.

        :returns: The headers, which are never logged.
        :raises SmarterCloudDriveError: If Google refuses the service account.
        """
        if self._token is None:
            key = self.service_account_key()
            data = {"grant_type": JWT_BEARER_GRANT, "assertion": self.assertion(key)}
            with self.http_client() as client:
                response = client.post(GOOGLE_TOKEN_ENDPOINT, data=data)
            try:
                token: OAuthToken = token_from_response(response)
            except SmarterOAuthError as e:
                raise SmarterCloudDriveError(f"Google refused the service account: {e}") from e
            self._token = token.access_token
        headers = {"Authorization": f"Bearer {self._token}"}
        return headers

    def list_files(self) -> list[RemoteFile]:
        """
        List the plugin's folder and its subfolders, one folder at a time.

        :returns: At most :data:`MAX_REMOTE_FILES` files.
        :raises SmarterCloudDriveError: If Google refuses, e.g. the folder isn't shared with the service account.
        """
        files = self.walk(self.plugin_data.folder)
        return files

    def remote_file(self, item: SmarterDictType, path: str) -> Optional[RemoteFile]:
        """
        Return the file that an item of a listing describes.

        :param item: The item.
        :param path: Its folder's path inside the plugin's folder.
        :returns: The file, or None for a Google format that can't be downloaded or exported, e.g. a form.
        """
        name = item.get("name")
        file_id = item.get("id")
        content_type = item.get("mimeType")
        if not isinstance(name, str) or not isinstance(file_id, str) or not isinstance(content_type, str):
            return None
        size = 0
        if content_type.startswith(GOOGLE_TYPE_PREFIX):
            export = export_of(content_type)
            if export is None:
                return None
            content_type, extension = export
            name = f"{name}.{extension}"
        elif isinstance(item.get("size"), str) and item["size"].isdigit():
            # the Drive API reports a size as a string of digits.
            size = int(item["size"])
        remote_file = RemoteFile(
            key=f"{path}{name}",
            size=size,
            last_modified=self.parse_time(item.get("modifiedTime")),
            id=file_id,
            content_type=content_type,
        )
        return remote_file

    def children(self, client: httpx2.Client, folder: str, path: str) -> tuple[list[RemoteFile], list[tuple[str, str]]]:
        """
        List one folder's items, every page of them.

        :param client: The http client.
        :param folder: The folder's id.
        :param path: The folder's path inside the plugin's folder, e.g. ``week-1/``.
        :returns: The files, and each subfolder's id and path.
        """
        if not GOOGLE_FOLDER_ID_PATTERN.match(folder):
            # the id goes in a query, so only the characters of a Drive id are allowed.
            raise SmarterCloudDriveError("Google Drive listed a folder whose id isn't valid.")
        files: list[RemoteFile] = []
        subfolders: list[tuple[str, str]] = []
        params = {
            "q": f"'{folder}' in parents and trashed = false",
            "fields": LIST_FIELDS,
            "pageSize": "1000",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        while True:
            response = client.get(DRIVE_FILES_API, params=params, headers=self.headers())
            page = self.response_json(response, "list the Google Drive folder")
            items = page.get("files")
            if not isinstance(items, list):
                raise SmarterCloudDriveError("Google Drive's listing has no files.")
            for item in items:
                if not isinstance(item, dict):
                    continue
                if item.get("mimeType") == FOLDER_TYPE and isinstance(item.get("id"), str):
                    subfolders.append((item["id"], f"{path}{item.get('name')}/"))
                    continue
                remote_file = self.remote_file(item, path)
                if remote_file is not None:
                    files.append(remote_file)
            next_page = page.get("nextPageToken")
            if not isinstance(next_page, str):
                break
            params["pageToken"] = next_page
        return files, subfolders

    def stream(self, file_id: str) -> StreamedFile:
        """
        Open a file for streaming: its bytes, or a Google format's export.

        :param file_id: Google Drive's id of the file.
        :returns: The file, open for reading.
        :raises SmarterCloudDriveFileTooLargeError: If it is larger than
            :data:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.MAX_STREAMED_FILE_BYTES`.
        :raises SmarterCloudDriveError: If Google refuses, e.g. the file is no longer shared.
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
        Read a file's details, then send the request for its bytes, or its export.

        :param client: The http client, which the streamed file closes.
        :param file_id: Google Drive's id of the file.
        :returns: The file, open for reading.
        """
        file_url = f"{DRIVE_FILES_API}/{quote(file_id, safe='')}"
        params = {"fields": "id, name, mimeType, size", "supportsAllDrives": "true"}
        response = client.get(file_url, params=params, headers=self.headers())
        item = self.response_json(response, "read the file's details")
        name = str(item.get("name") or file_id)
        content_type = str(item.get("mimeType") or "application/octet-stream")
        export = export_of(content_type)
        if export is not None:
            export_type, extension = export
            request = client.build_request(
                "GET", f"{file_url}/export", params={"mimeType": export_type}, headers=self.headers()
            )
            streamed = self.open_stream(client, request, f"{name}.{extension}", export_type)
            return streamed
        if content_type.startswith(GOOGLE_TYPE_PREFIX):
            raise SmarterCloudDriveError(f"{name} is a Google format that can't be downloaded.")
        size = item.get("size")
        if isinstance(size, str) and size.isdigit():
            self.require_streamable_size(name, int(size))
        request = client.build_request(
            "GET", file_url, params={"alt": "media", "supportsAllDrives": "true"}, headers=self.headers()
        )
        streamed = self.open_stream(client, request, name, content_type)
        return streamed


__all__ = ["GoogleDrive", "ServiceAccountKey"]
