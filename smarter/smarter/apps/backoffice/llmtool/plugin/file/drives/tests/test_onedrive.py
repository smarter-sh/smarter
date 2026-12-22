"""Test :class:`smarter.apps.backoffice.llmtool.plugin.file.drives.onedrive.OneDriveDrive`, through its FileLibraryPlugin."""

import httpx2

from smarter.apps.backoffice.llmtool.plugin.file.drives import (
    SmarterCloudDriveError,
    SmarterCloudDriveFileTooLargeError,
    cloud_drive,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.onedrive import (
    GRAPH_API,
    MICROSOFT_LOGIN,
    MICROSOFT_SCOPE,
    OneDriveDrive,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.streaming import (
    MAX_STREAMED_FILE_BYTES,
)
from smarter.lib.typing import SmarterDictType

from .base_classes import DriveTestBase, json_response

ROOT = f"{GRAPH_API}/me/drive/root:/Course/Slides:"
"""The url of the test plugin's folder, by its path in the person's own OneDrive."""
ROOT_CHILDREN = f"{ROOT}/children"
WEEK_1 = f"{GRAPH_API}/me/drive/items/item-week-1"
DIAGRAMS_CHILDREN = f"{GRAPH_API}/me/drive/items/item-diagrams/children"
NEXT_PAGE = f"{GRAPH_API}/me/drive/items/item-diagrams/children?$skiptoken=2"


def item(item_id: str, name: str, **fields) -> SmarterDictType:
    """Return a child of a OneDrive folder."""
    value: SmarterDictType = {"id": item_id, "name": name, "lastModifiedDateTime": "2026-01-05T12:00:00Z"}
    value.update(fields)
    return value


ROOT_PAGE: SmarterDictType = {
    "value": [
        item("item-week-1", "Week-1.pdf", size=1200, file={"mimeType": "application/pdf"}),
        item("item-diagrams", "Diagrams", folder={"childCount": 2}),
        item("item-notebook", "Notes", package={"type": "oneNote"}),
    ]
}
"""The folder: a file, a subfolder, and a OneNote notebook, which isn't a file."""
DIAGRAMS_FIRST_PAGE: SmarterDictType = {
    "value": [
        item(
            "item-network",
            "Network.png",
            size=800,
            file={"mimeType": "image/png"},
            lastModifiedDateTime="2026-01-12T12:00:00Z",
        )
    ],
    "@odata.nextLink": NEXT_PAGE,
}
DIAGRAMS_SECOND_PAGE: SmarterDictType = {
    "value": [item("item-flow", "Flow.svg", size=300, file={}, lastModifiedDateTime="2026-01-19T12:00:00Z")]
}
"""The subfolder's second page: a file whose type OneDrive doesn't report."""


class TestOneDriveDrive(DriveTestBase):
    """A OneDrive plugin walks its folder one folder at a time, and streams a file with the bearer token."""

    def new_onedrive_plugin(self, name: str = "test_onedrive", **source_fields):
        """Create a OneDrive plugin, authorized, with its folder's listing."""
        plugin = self.new_drive_plugin("onedrive-plugin.yaml", name, **source_fields)
        self.authorize(plugin)
        self.http.route("GET", ROOT_CHILDREN, json_response(ROOT_PAGE))
        self.http.route(
            "GET", DIAGRAMS_CHILDREN, json_response(DIAGRAMS_FIRST_PAGE), json_response(DIAGRAMS_SECOND_PAGE)
        )
        return plugin

    def test_oauth_endpoints(self):
        """The endpoints are the plugin's tenant's, with response_mode=query, and a refresh repeats the scopes."""
        plugin = self.new_drive_plugin("onedrive-plugin.yaml", "test_onedrive_tenant", tenant="contoso.example")
        plugin_data = self.plugin_data_of(plugin)
        endpoints = OneDriveDrive.oauth_endpoints(plugin_data)
        self.assertEqual(endpoints.authorization_endpoint, f"{MICROSOFT_LOGIN}/contoso.example/oauth2/v2.0/authorize")
        self.assertEqual(endpoints.token_endpoint, f"{MICROSOFT_LOGIN}/contoso.example/oauth2/v2.0/token")
        self.assertEqual(endpoints.scope, MICROSOFT_SCOPE)
        self.assertEqual(endpoints.authorization_parameters, {"response_mode": "query"})
        self.assertTrue(endpoints.refresh_with_scope)
        self.assertTrue(OneDriveDrive.streams_files)

    def test_find_walks_the_folder(self):
        """The tool call lists the folder and its subfolder, every page, with the bearer token."""
        plugin = self.new_onedrive_plugin()
        files = self.find(plugin)
        names = [described["name"] for described in files]
        self.assertEqual(names, ["Flow.svg", "Network.png", "Week-1.pdf"])
        self.assertEqual(files[1]["folder"], "Diagrams")
        self.assertEqual(files[1]["type"], "image/png")
        # a file whose type OneDrive doesn't report goes by its extension.
        self.assertEqual(files[0]["type"], "image/svg+xml")
        request = self.http.sent_to(ROOT_CHILDREN)[0]
        self.assertEqual(request.headers["Authorization"], "Bearer test-access-token")
        self.assertEqual(request.url.params.get("$top"), "200")
        self.assertEqual(len(self.http.sent_to(DIAGRAMS_CHILDREN)), 2)

    def test_root_urls(self):
        """The folder is addressed by its item id, its path, or the drive's root, in the person's or another drive."""
        by_item = self.new_drive_plugin(
            "onedrive-plugin.yaml", "test_onedrive_item", folder=None, itemId="01ABC!123", driveId="b!drive"
        )
        drive = cloud_drive(self.plugin_data_of(by_item))
        assert isinstance(drive, OneDriveDrive)
        self.assertEqual(drive.root_url, f"{GRAPH_API}/drives/b!drive/items/01ABC!123")
        at_root = self.new_drive_plugin("onedrive-plugin.yaml", "test_onedrive_root", folder=None)
        drive = cloud_drive(self.plugin_data_of(at_root))
        assert isinstance(drive, OneDriveDrive)
        self.assertEqual(drive.root_url, f"{GRAPH_API}/me/drive/root")
        spaced = self.new_drive_plugin("onedrive-plugin.yaml", "test_onedrive_spaced", folder="/Course Notes/Week 1")
        drive = cloud_drive(self.plugin_data_of(spaced))
        assert isinstance(drive, OneDriveDrive)
        self.assertEqual(drive.root_url, f"{GRAPH_API}/me/drive/root:/Course%20Notes/Week%201:")

    def test_next_page_must_be_graphs(self):
        """A next page outside Microsoft Graph is refused, so the bearer token is never sent elsewhere."""
        plugin = self.new_onedrive_plugin("test_onedrive_next_page")
        page = dict(ROOT_PAGE)
        page["@odata.nextLink"] = "https://attacker.example/children"
        self.http.route("GET", ROOT_CHILDREN, json_response(page))
        drive = cloud_drive(self.plugin_data_of(plugin))
        with self.assertRaises(SmarterCloudDriveError):
            drive.list_files()
        self.assertEqual(self.http.sent_to("https://attacker.example/children"), [])

    def test_listing_without_value(self):
        """A listing without its value is an error."""
        plugin = self.new_onedrive_plugin("test_onedrive_bad_listing")
        self.http.route("GET", ROOT_CHILDREN, json_response({}))
        drive = cloud_drive(self.plugin_data_of(plugin))
        with self.assertRaises(SmarterCloudDriveError):
            drive.list_files()

    def test_stream(self):
        """A file streams from Graph's /content, with its name, its type and its size."""
        plugin = self.new_onedrive_plugin("test_onedrive_stream")
        self.http.route(
            "GET",
            WEEK_1,
            json_response(
                {"id": "item-week-1", "name": "Week-1.pdf", "size": 9, "file": {"mimeType": "application/pdf"}}
            ),
        )
        self.http.route("GET", f"{WEEK_1}/content", httpx2.Response(200, content=b"%PDF-1.7\n"))
        streamed = plugin.stream_file("item-week-1")
        self.assertEqual((streamed.name, streamed.content_type, streamed.size), ("Week-1.pdf", "application/pdf", 9))
        self.assertEqual(b"".join(streamed.chunks()), b"%PDF-1.7\n")
        self.assertTrue(streamed.closed)
        content_request = self.http.sent_to(f"{WEEK_1}/content")[0]
        self.assertEqual(content_request.headers["Authorization"], "Bearer test-access-token")

    def test_stream_follows_a_redirect_without_the_token(self):
        """Graph's redirect to a download url is followed, to https only, without the bearer token."""
        plugin = self.new_onedrive_plugin("test_onedrive_redirect")
        self.http.route("GET", WEEK_1, json_response({"id": "item-week-1", "name": "Week-1.pdf", "file": {}}))
        download = "https://download.onedrive.example/week-1"
        self.http.route("GET", f"{WEEK_1}/content", httpx2.Response(302, headers={"Location": download}))
        self.http.route("GET", download, httpx2.Response(200, content=b"bytes"))
        streamed = plugin.stream_file("item-week-1")
        self.assertEqual(streamed.content_type, "application/octet-stream")
        self.assertEqual(b"".join(streamed.chunks()), b"bytes")
        self.assertNotIn("Authorization", self.http.sent_to(download)[0].headers)
        self.http.route("GET", f"{WEEK_1}/content", httpx2.Response(302, headers={"Location": "http://x.example/"}))
        with self.assertRaises(SmarterCloudDriveError):
            plugin.stream_file("item-week-1")

    def test_stream_refuses_a_large_file(self):
        """A file larger than the cap is refused before its content is asked for."""
        plugin = self.new_onedrive_plugin("test_onedrive_large")
        too_large = MAX_STREAMED_FILE_BYTES + 1
        self.http.route("GET", WEEK_1, json_response({"name": "Video.mp4", "size": too_large, "file": {}}))
        with self.assertRaises(SmarterCloudDriveFileTooLargeError):
            plugin.stream_file("item-week-1")
        self.assertEqual(self.http.sent_to(f"{WEEK_1}/content"), [])

    def test_stream_of_a_deleted_file(self):
        """A file that Graph can't find is an error."""
        plugin = self.new_onedrive_plugin("test_onedrive_deleted")
        with self.assertRaises(SmarterCloudDriveError):
            plugin.stream_file("item-week-1")

    def test_onedrive_is_not_redirected_to(self):
        """OneDrive's files are streamed, never redirected to."""
        plugin = self.new_onedrive_plugin("test_onedrive_not_redirected")
        with self.assertRaises(SmarterCloudDriveError):
            plugin.download_url("Week-1.pdf", "item-week-1")
