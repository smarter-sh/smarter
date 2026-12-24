"""Test :class:`smarter.apps.backoffice.llmtool.plugin.file.drives.dropbox.DropboxDrive`, through its FileLibraryPlugin."""

from unittest import mock

import httpx2

from smarter.apps.backoffice.llmtool.plugin.file.drives import (
    SmarterCloudDriveError,
    SmarterCloudDriveOAuthError,
    cloud_drive,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.dropbox import (
    DROPBOX_API,
    DROPBOX_AUTHORIZATION_ENDPOINT,
    DROPBOX_SCOPE,
    DROPBOX_TOKEN_ENDPOINT,
    DropboxDrive,
    relative_key,
)
from smarter.apps.backoffice.llmtool.plugin.file.file_library import FileLink
from smarter.lib.typing import SmarterDictType

from .base_classes import DriveTestBase, json_response

LIST_FOLDER = f"{DROPBOX_API}/files/list_folder"
LIST_FOLDER_CONTINUE = f"{DROPBOX_API}/files/list_folder/continue"
TEMPORARY_LINK = f"{DROPBOX_API}/files/get_temporary_link"
FILE_LOGGER = "smarter.apps.backoffice.llmtool.plugin.file.file_library.base_logger"


def entry(path: str, tag: str = "file", **fields) -> SmarterDictType:
    """Return an entry of a Dropbox listing, whose path_lower is its path in lower case."""
    value: SmarterDictType = {".tag": tag, "path_display": path, "path_lower": path.lower(), "name": path}
    if tag == "file":
        value.update({"id": f"id:{path.lower()}", "size": 1000, "server_modified": "2026-01-05T12:00:00Z"})
    value.update(fields)
    return value


FIRST_PAGE: SmarterDictType = {
    "entries": [
        entry("/Course/Slides", tag="folder"),
        entry("/Course/Slides/Week-1.pdf", server_modified="2026-01-05T12:00:00Z"),
        entry("/Course/Slides/Diagrams", tag="folder"),
        entry("/Course/Slides/Diagrams/Network.png", server_modified="2026-01-12T12:00:00Z"),
    ],
    "cursor": "cursor-1",
    "has_more": True,
}
"""The first page of the recursive listing: the folder itself, a file, a subfolder and its file."""
SECOND_PAGE: SmarterDictType = {
    "entries": [
        entry("/Course/Slides/Week-2.pdf", server_modified="2026-01-19T12:00:00Z"),
        entry("/Course/Slides/Old.pdf", tag="deleted"),
        entry("/Elsewhere/Secret.pdf"),
    ],
    "cursor": "cursor-2",
    "has_more": False,
}
"""The second page: a file, a deleted entry, and a file outside the folder, which is never listed."""


class TestDropboxDrive(DriveTestBase):
    """A Dropbox plugin lists its folder recursively, page by page, and opens a file with a temporary link."""

    def new_dropbox_plugin(self, name: str = "test_dropbox", **source_fields):
        """Create a Dropbox plugin, authorized, with its folder's two pages of listing."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", name, **source_fields)
        self.authorize(plugin)
        self.http.route("POST", LIST_FOLDER, json_response(FIRST_PAGE))
        self.http.route("POST", LIST_FOLDER_CONTINUE, json_response(SECOND_PAGE))
        return plugin

    def test_oauth_endpoints(self):
        """Dropbox's endpoints are fixed, ask for read-only scopes, and for a refresh token."""
        endpoints = DropboxDrive.oauth_endpoints(mock.MagicMock())
        self.assertEqual(endpoints.authorization_endpoint, DROPBOX_AUTHORIZATION_ENDPOINT)
        self.assertEqual(endpoints.token_endpoint, DROPBOX_TOKEN_ENDPOINT)
        self.assertEqual(endpoints.scope, DROPBOX_SCOPE)
        self.assertEqual(endpoints.authorization_parameters, {"token_access_type": "offline"})
        self.assertFalse(endpoints.refresh_with_scope)
        self.assertTrue(DropboxDrive.authorizes_with_oauth)
        self.assertFalse(DropboxDrive.streams_files)

    def test_relative_key(self):
        """A key is the path inside the folder, in Dropbox's case, compared case-insensitively."""
        self.assertEqual(relative_key("/Course", entry("/COURSE/Week-1.pdf")), "Week-1.pdf")
        self.assertEqual(relative_key("", entry("/Course/Week-1.pdf")), "Course/Week-1.pdf")
        self.assertIsNone(relative_key("/Course", entry("/Courses/Week-1.pdf")))
        self.assertIsNone(relative_key("/Course", {"path_lower": "/course/x"}))

    def test_find_lists_the_folder_and_its_subfolders(self):
        """The tool call lists both pages of the recursive listing, with the bearer token, and nothing outside."""
        plugin = self.new_dropbox_plugin()
        files = self.find(plugin)
        names = [described["name"] for described in files]
        self.assertEqual(names, ["Week-2.pdf", "Network.png", "Week-1.pdf"])
        self.assertEqual(files[1]["folder"], "Diagrams")
        self.assertEqual(files[1]["type"], "image/png")
        first_request = self.http.sent_to(LIST_FOLDER)[0]
        self.assertEqual(first_request.headers["Authorization"], "Bearer test-access-token")
        body = first_request.read()
        self.assertIn(b'"recursive":true', body.replace(b" ", b""))
        self.assertIn(b'"path":"/Course/Slides"', body.replace(b" ", b""))
        continued = self.http.sent_to(LIST_FOLDER_CONTINUE)[0].read()
        self.assertIn(b"cursor-1", continued)
        # the link carries Dropbox's id of the file, by which it is opened.
        token = files[0]["url"].rstrip("/").rsplit("/", 1)[-1]
        link = FileLink.from_token(token)
        self.assertEqual(link.file_id, "id:/course/slides/week-2.pdf")
        self.assertEqual(link.key, "Week-2.pdf")

    def test_listing_is_cached(self):
        """A second tool call reads the cached listing."""
        plugin = self.new_dropbox_plugin("test_dropbox_cached")
        plugin.tool_call_fetch_plugin_response({})
        plugin.tool_call_fetch_plugin_response({})
        self.assertEqual(len(self.http.sent_to(LIST_FOLDER)), 1)

    def test_listing_failure_returns_no_files(self):
        """A folder that Dropbox can't list returns no files, logs the drive's help, and isn't cached."""
        plugin = self.new_dropbox_plugin("test_dropbox_failure")
        self.http.route("POST", LIST_FOLDER, json_response({"error_summary": "path/not_found/"}, status=409))
        with mock.patch(FILE_LOGGER) as logger:
            self.assertEqual(plugin.tool_call_fetch_plugin_response({}), [])
        message = logger.warning.call_args.args
        self.assertIn(DropboxDrive.listing_help, message)
        self.http.route("POST", LIST_FOLDER, json_response(FIRST_PAGE))
        self.assertNotEqual(plugin.tool_call_fetch_plugin_response({}), [])

    def test_revoked_credentials(self):
        """A 401 names the operation and the status, and never Dropbox's error body."""
        plugin = self.new_dropbox_plugin("test_dropbox_revoked")
        self.http.route("POST", LIST_FOLDER, json_response({"error_summary": "/Course/Private"}, status=401))
        drive = cloud_drive(self.plugin_data_of(plugin))
        with self.assertRaises(SmarterCloudDriveError) as raised:
            drive.list_files()
        self.assertIn("HTTP 401", str(raised.exception))
        self.assertNotIn("Private", str(raised.exception))

    def test_unanswerable_listing(self):
        """A listing without entries, or that isn't JSON, is an error."""
        plugin = self.new_dropbox_plugin("test_dropbox_bad_listing")
        drive = cloud_drive(self.plugin_data_of(plugin))
        self.http.route("POST", LIST_FOLDER, json_response({"cursor": "x"}))
        with self.assertRaises(SmarterCloudDriveError):
            drive.list_files()
        self.http.route("POST", LIST_FOLDER, httpx2.Response(200, text="<html>maintenance</html>"))
        with self.assertRaises(SmarterCloudDriveError):
            drive.list_files()

    def test_not_authorized(self):
        """A plugin that no one authorized can't list its folder."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_dropbox_unauthorized")
        drive = cloud_drive(self.plugin_data_of(plugin))
        with self.assertRaises(SmarterCloudDriveOAuthError):
            drive.list_files()
        self.assertEqual(self.http.requests, [])

    def test_download_url(self):
        """A file opens through Dropbox's temporary link, which must be https."""
        plugin = self.new_dropbox_plugin("test_dropbox_download")
        link = "https://content.dropboxapi.example/t/abc"
        self.http.route("POST", TEMPORARY_LINK, json_response({"link": link}))
        url = plugin.download_url("Week-1.pdf", "id:/course/slides/week-1.pdf")
        self.assertEqual(url, link)
        sent = self.http.sent_to(TEMPORARY_LINK)[0]
        self.assertIn(b"id:/course/slides/week-1.pdf", sent.read())
        self.http.route("POST", TEMPORARY_LINK, json_response({"link": "http://content.example/t/abc"}))
        with self.assertRaises(SmarterCloudDriveError):
            plugin.download_url("Week-1.pdf", "id:/course/slides/week-1.pdf")
        self.http.route("POST", TEMPORARY_LINK, json_response({}))
        with self.assertRaises(SmarterCloudDriveError):
            plugin.download_url("Week-1.pdf", "id:/course/slides/week-1.pdf")

    def test_dropbox_is_not_streamed(self):
        """Dropbox's files are redirected to, never streamed."""
        plugin = self.new_dropbox_plugin("test_dropbox_not_streamed")
        with self.assertRaises(SmarterCloudDriveError):
            plugin.stream_file("id:/course/slides/week-1.pdf")
