"""Test :class:`smarter.apps.backoffice.llmtool.plugin.file.drives.google_drive.GoogleDrive`, through its FileLibraryPlugin."""

from urllib.parse import parse_qs

import httpx2
import jwt
from cache_results import lazy_cache

from smarter.apps.backoffice.llmtool.plugin.file.drives import (
    SmarterCloudDriveError,
    SmarterCloudDriveFileTooLargeError,
    cloud_drive,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.google_drive import (
    DRIVE_FILES_API,
    GOOGLE_DRIVE_SCOPE,
    GOOGLE_TOKEN_ENDPOINT,
    JWT_BEARER_GRANT,
    XLSX,
    GoogleDrive,
    export_of,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.streaming import (
    MAX_STREAMED_FILE_BYTES,
)
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    FileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.tests.factories import secret_factory
from smarter.apps.core.secret.models import Secret
from smarter.lib.typing import SmarterDictType

from .base_classes import SERVICE_ACCOUNT_EMAIL, DriveTestBase, json_response

FOLDER_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz"
"""The test plugin's folder."""
SUBFOLDER_ID = "1SubFolderIdOfTheDiagrams"
TOKEN_RESPONSE: SmarterDictType = {"access_token": "test-google-token", "token_type": "Bearer", "expires_in": 3599}


def item(item_id: str, name: str, mime_type: str, **fields) -> SmarterDictType:
    """Return an item of a Google Drive listing."""
    value: SmarterDictType = {
        "id": item_id,
        "name": name,
        "mimeType": mime_type,
        "modifiedTime": "2026-01-05T12:00:00.000Z",
    }
    value.update(fields)
    return value


def listing(request: httpx2.Request) -> httpx2.Response:
    """Answer a listing of a folder: the plugin's, in two pages, or its subfolder's."""
    query = request.url.params.get("q", "")
    page: SmarterDictType
    if SUBFOLDER_ID in query:
        page = {"files": [item("file-network", "Network.png", "image/png", size="800")]}
        return json_response(page)
    if request.url.params.get("pageToken") == "page-2":
        page = {
            "files": [
                item("file-form", "Survey", "application/vnd.google-apps.form"),
                item("file-grades", "Grades", "application/vnd.google-apps.spreadsheet"),
            ]
        }
        return json_response(page)
    page = {
        "files": [
            item("file-week-1", "Week-1.pdf", "application/pdf", size="1200", modifiedTime="2026-01-19T12:00:00Z"),
            item("file-slides", "Week 2", "application/vnd.google-apps.presentation"),
            item(SUBFOLDER_ID, "Diagrams", "application/vnd.google-apps.folder"),
        ],
        "nextPageToken": "page-2",
    }
    return json_response(page)


class TestGoogleDrive(DriveTestBase):
    """A Google Drive plugin signs in as a service account, walks its folder, and streams files and exports."""

    def new_google_plugin(self, name: str = "test_google_drive", **source_fields):
        """Create a Google Drive plugin, with Google's token endpoint and the folder's listing."""
        plugin = self.new_drive_plugin("google-drive-plugin.yaml", name, **source_fields)
        self.http.route("POST", GOOGLE_TOKEN_ENDPOINT, json_response(TOKEN_RESPONSE))
        self.http.route("GET", DRIVE_FILES_API, listing)
        return plugin

    def test_export_of(self):
        """Docs, Slides and Drawings export to PDF, Sheets to xlsx, and other formats not at all."""
        self.assertEqual(export_of("application/vnd.google-apps.document"), ("application/pdf", "pdf"))
        self.assertEqual(export_of("application/vnd.google-apps.spreadsheet"), (XLSX, "xlsx"))
        self.assertIsNone(export_of("application/vnd.google-apps.form"))
        self.assertIsNone(export_of("application/pdf"))
        self.assertFalse(GoogleDrive.authorizes_with_oauth)
        self.assertTrue(GoogleDrive.streams_files)
        self.assertIsNone(GoogleDrive.oauth_endpoints(None))  # type: ignore[arg-type]

    def test_signs_in_as_the_service_account(self):
        """The token request carries an RS256 assertion of the service account, for read-only Drive, to Google."""
        plugin = self.new_google_plugin()
        plugin.tool_call_fetch_plugin_response({})
        token_requests = self.http.sent_to(GOOGLE_TOKEN_ENDPOINT)
        # one token for the whole listing, at the fixed endpoint, never the key file's token_uri.
        self.assertEqual(len(token_requests), 1)
        self.assertEqual(self.http.sent_to("https://attacker.example/token"), [])
        form = parse_qs(token_requests[0].read().decode())
        self.assertEqual(form["grant_type"], [JWT_BEARER_GRANT])
        claims = jwt.decode(
            form["assertion"][0],
            self.service_account_public_key,
            algorithms=["RS256"],
            audience=GOOGLE_TOKEN_ENDPOINT,
        )
        self.assertEqual(claims["iss"], SERVICE_ACCOUNT_EMAIL)
        self.assertEqual(claims["scope"], GOOGLE_DRIVE_SCOPE)
        self.assertLessEqual(claims["exp"] - claims["iat"], 3600)
        self.assertEqual(jwt.get_unverified_header(form["assertion"][0])["kid"], "0123456789abcdef")
        listing_request = self.http.sent_to(DRIVE_FILES_API)[0]
        self.assertEqual(listing_request.headers["Authorization"], "Bearer test-google-token")

    def test_find_walks_the_folder(self):
        """The tool call lists every page and subfolder, exports Google formats, and skips those it can't."""
        plugin = self.new_google_plugin("test_google_drive_find")
        files = self.find(plugin)
        by_name = {described["name"]: described for described in files}
        self.assertEqual(set(by_name), {"Week-1.pdf", "Week 2.pdf", "Grades.xlsx", "Network.png"})
        self.assertEqual(by_name["Week 2.pdf"]["type"], "application/pdf")
        self.assertEqual(by_name["Grades.xlsx"]["type"], XLSX)
        self.assertEqual(by_name["Network.png"]["folder"], "Diagrams")
        self.assertEqual(by_name["Week-1.pdf"]["size"], 1200)
        self.assertEqual(files[0]["name"], "Week-1.pdf")
        first_query = self.http.sent_to(DRIVE_FILES_API)[0].url.params["q"]
        self.assertEqual(first_query, f"'{FOLDER_ID}' in parents and trashed = false")

    def test_filters_go_by_the_drive_content_type(self):
        """A content-type filter applies the type that Google reports, the export's for a Google format."""
        plugin = self.new_google_plugin("test_google_drive_filtered")
        plugin_data = self.plugin_data_of(plugin)
        plugin_data.content_types = ["application/pdf"]
        plugin_data.save()
        lazy_cache.clear()
        reloaded = FileLibraryPlugin(plugin_id=plugin.id, user_profile=self.user_profile)
        files = self.find(reloaded)
        names = sorted(described["name"] for described in files)
        self.assertEqual(names, ["Week 2.pdf", "Week-1.pdf"])

    def test_invalid_folder_id(self):
        """A folder id that isn't a Drive id never reaches a query."""
        plugin = self.new_google_plugin("test_google_drive_folder")
        plugin_data = self.plugin_data_of(plugin)
        plugin_data.folder = "x' or name contains 'a"
        drive = cloud_drive(plugin_data)
        with self.assertRaises(SmarterCloudDriveError):
            drive.list_files()

    def test_refused_service_account(self):
        """A service account that Google refuses lists no files."""
        plugin = self.new_google_plugin("test_google_drive_refused")
        self.http.route("POST", GOOGLE_TOKEN_ENDPOINT, json_response({"error": "invalid_grant"}, status=400))
        drive = cloud_drive(self.plugin_data_of(plugin))
        with self.assertRaises(SmarterCloudDriveError) as raised:
            drive.list_files()
        self.assertIn("refused the service account", str(raised.exception))

    def test_unreadable_key(self):
        """A Secret that isn't a service account's key is an error that doesn't quote it, and shows no email."""
        plugin = self.new_google_plugin("test_google_drive_bad_key", serviceAccountKey="test_google_not_a_key")
        secret = secret_factory(self.user_profile, "test_google_not_a_key", '{"private_key": "abc"}')
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        drive = cloud_drive(self.plugin_data_of(plugin))
        self.assertIsNone(drive.service_account_email())
        with self.assertRaises(SmarterCloudDriveError) as raised:
            drive.list_files()
        self.assertNotIn("abc", str(raised.exception))
        unsigned = secret_factory(
            self.user_profile,
            "test_google_not_a_key",
            '{"client_email": "a@example.com", "private_key": "not a pem"}',
        )
        self.assertEqual(unsigned.pk, secret.pk)
        with self.assertRaises(SmarterCloudDriveError) as raised:
            drive.list_files()
        self.assertIn("can't sign", str(raised.exception))

    def test_missing_key(self):
        """A key's Secret that doesn't exist is an error."""
        plugin = self.new_google_plugin("test_google_drive_no_key", serviceAccountKey="test_google_missing")
        drive = cloud_drive(self.plugin_data_of(plugin))
        with self.assertRaises(SmarterCloudDriveError):
            drive.list_files()

    def test_service_account_email(self):
        """The drive reports the service account's email, with which the folder is shared."""
        plugin = self.new_google_plugin("test_google_drive_email")
        drive = cloud_drive(self.plugin_data_of(plugin))
        self.assertEqual(drive.service_account_email(), SERVICE_ACCOUNT_EMAIL)

    def test_stream_a_file(self):
        """A file streams with alt=media, its name and Google's content type."""
        plugin = self.new_google_plugin("test_google_drive_stream")
        file_url = f"{DRIVE_FILES_API}/file-week-1"
        details = {"id": "file-week-1", "name": "Week-1.pdf", "mimeType": "application/pdf", "size": "9"}
        self.http.route(
            "GET",
            file_url,
            json_response(details),
            httpx2.Response(200, content=b"%PDF-1.7\n", headers={"Content-Length": "9"}),
        )
        streamed = plugin.stream_file("file-week-1")
        self.assertEqual((streamed.name, streamed.content_type, streamed.size), ("Week-1.pdf", "application/pdf", 9))
        self.assertEqual(b"".join(streamed.chunks()), b"%PDF-1.7\n")
        media_request = self.http.sent_to(file_url)[1]
        self.assertEqual(media_request.url.params["alt"], "media")

    def test_stream_an_export(self):
        """A Google format streams as its export, named with the export's extension."""
        plugin = self.new_google_plugin("test_google_drive_export")
        file_url = f"{DRIVE_FILES_API}/file-grades"
        details = {"id": "file-grades", "name": "Grades", "mimeType": "application/vnd.google-apps.spreadsheet"}
        self.http.route("GET", file_url, json_response(details))
        self.http.route("GET", f"{file_url}/export", httpx2.Response(200, content=b"PK\x03\x04"))
        streamed = plugin.stream_file("file-grades")
        self.assertEqual((streamed.name, streamed.content_type, streamed.size), ("Grades.xlsx", XLSX, 4))
        self.assertEqual(b"".join(streamed.chunks()), b"PK\x03\x04")
        self.assertEqual(self.http.sent_to(f"{file_url}/export")[0].url.params["mimeType"], XLSX)

    def test_stream_refuses_what_it_cant_send(self):
        """A form can't be streamed, nor a file larger than the cap, nor one whose download fails."""
        plugin = self.new_google_plugin("test_google_drive_refuse")
        form_url = f"{DRIVE_FILES_API}/file-form"
        self.http.route(
            "GET", form_url, json_response({"name": "Survey", "mimeType": "application/vnd.google-apps.form"})
        )
        with self.assertRaises(SmarterCloudDriveError):
            plugin.stream_file("file-form")
        video_url = f"{DRIVE_FILES_API}/file-video"
        too_large = str(MAX_STREAMED_FILE_BYTES + 1)
        self.http.route(
            "GET", video_url, json_response({"name": "Video.mp4", "mimeType": "video/mp4", "size": too_large})
        )
        with self.assertRaises(SmarterCloudDriveFileTooLargeError):
            plugin.stream_file("file-video")
        gone_url = f"{DRIVE_FILES_API}/file-gone"
        self.http.route(
            "GET",
            gone_url,
            json_response({"name": "Gone.pdf", "mimeType": "application/pdf", "size": "5"}),
            httpx2.Response(403),
        )
        with self.assertRaises(SmarterCloudDriveError):
            plugin.stream_file("file-gone")
