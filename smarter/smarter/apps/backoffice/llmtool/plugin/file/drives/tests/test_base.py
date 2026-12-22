"""Test :class:`smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive`, what every cloud drive shares."""

from datetime import datetime, timezone
from unittest import mock

import httpx2

from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary
from smarter.apps.backoffice.llmtool.plugin.file.drives import (
    CLOUD_DRIVES,
    CloudDrive,
    SmarterCloudDriveError,
    SmarterCloudDriveFileTooLargeError,
    cloud_drive,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.dropbox import (
    DropboxDrive,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.streaming import (
    MAX_STREAMED_FILE_BYTES,
)
from smarter.apps.core.infrastructure.services.remote_storage import RemoteFile

from .base_classes import CLIENT_SECRET, CLIENT_SECRET_NAME, DriveTestBase

BASE = "smarter.apps.backoffice.llmtool.plugin.file.drives.base"
REAL_HTTP_CLIENT = CloudDrive.http_client
"""The real http client, which the tests' base class replaces with the fake for every test."""


class FolderDrive(CloudDrive):
    """A drive whose folders each hold one file and one subfolder, without end, to test the walk's caps."""

    source = "test"
    name = "Test drive"

    def list_files(self) -> list[RemoteFile]:
        return self.walk("root")

    def children(self, client, folder, path):
        remote_file = RemoteFile(key=f"{path}file.pdf", size=1, last_modified=datetime(2026, 1, 1, tzinfo=timezone.utc))
        return [remote_file], [(f"{folder}/sub", f"{path}sub/")]


class TestCloudDrive(DriveTestBase):
    """The helpers that every drive uses, and the registry of drives."""

    def test_registry(self):
        """Each drive is registered by its source, and a bucket's source has no drive."""
        for source, drive_class in CLOUD_DRIVES.items():
            self.assertEqual(drive_class.source, source)
            self.assertTrue(drive_class.listing_help)
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_drive_registry")
        plugin_data = self.plugin_data_of(plugin)
        self.assertIsInstance(cloud_drive(plugin_data), DropboxDrive)
        bucket = PluginDataFileLibrary(source="s3")
        with self.assertRaises(SmarterCloudDriveError):
            cloud_drive(bucket)

    def test_http_client(self):
        """The real client follows no redirect, and names Smarter."""
        client = REAL_HTTP_CLIENT()
        self.addCleanup(client.close)
        self.assertFalse(client.follow_redirects)
        self.assertEqual(client.headers["User-Agent"], CloudDrive.USER_AGENT)

    def test_require_https(self):
        """A url that a drive gave Smarter must be https."""
        self.assertEqual(CloudDrive.require_https("https://a.example/"), "https://a.example/")
        with self.assertRaises(SmarterCloudDriveError):
            CloudDrive.require_https("http://a.example/")

    def test_parse_time(self):
        """A drive's time is read in ISO 8601, and a missing or unreadable one is the start of 1970."""
        epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(CloudDrive.parse_time("2026-01-05T12:00:00Z"), datetime(2026, 1, 5, 12, tzinfo=timezone.utc))
        self.assertEqual(CloudDrive.parse_time("2026-01-05T12:00:00"), datetime(2026, 1, 5, 12, tzinfo=timezone.utc))
        self.assertEqual(CloudDrive.parse_time(None), epoch)
        self.assertEqual(CloudDrive.parse_time("yesterday"), epoch)

    def test_response_json(self):
        """A drive's answer must be a JSON object, after a 200."""
        self.assertEqual(CloudDrive.response_json(httpx2.Response(200, json={"a": 1}), "x"), {"a": 1})
        for response in (
            httpx2.Response(401, json={}),
            httpx2.Response(500, json={}),
            httpx2.Response(200, text="not json"),
            httpx2.Response(200, json=[1]),
        ):
            with self.assertRaises(SmarterCloudDriveError):
                CloudDrive.response_json(response, "list the folder")

    def test_content_disposition_type(self):
        """Only types that can't run a script are shown in the browser."""
        for content_type in ("image/png", "audio/mpeg", "video/mp4", "application/pdf", "text/plain"):
            self.assertEqual(CloudDrive.content_disposition_type(content_type), "inline", content_type)
        for content_type in ("image/svg+xml", "text/html", "application/octet-stream", "application/javascript"):
            self.assertEqual(CloudDrive.content_disposition_type(content_type), "attachment", content_type)

    def test_require_streamable_size(self):
        """A file larger than the cap is refused, and one of unknown size is not."""
        CloudDrive.require_streamable_size("a.pdf", None)
        CloudDrive.require_streamable_size("a.pdf", MAX_STREAMED_FILE_BYTES)
        with self.assertRaises(SmarterCloudDriveFileTooLargeError):
            CloudDrive.require_streamable_size("a.pdf", MAX_STREAMED_FILE_BYTES + 1)

    def test_stream_response(self):
        """A download's response is a streamed file, unless it failed or reports a file that is too large."""
        client = self.http.client()
        streamed = CloudDrive.stream_response(
            client, httpx2.Response(200, content=b"abc", headers={"Content-Length": "3"}), "a.txt", "text/plain"
        )
        self.assertEqual(streamed.size, 3)
        streamed.close()
        with self.assertRaises(SmarterCloudDriveError):
            CloudDrive.stream_response(client, httpx2.Response(404), "a.txt", "text/plain")
        too_large = str(MAX_STREAMED_FILE_BYTES + 1)
        with self.assertRaises(SmarterCloudDriveFileTooLargeError):
            CloudDrive.stream_response(
                client, httpx2.Response(200, headers={"Content-Length": too_large}), "a.txt", "text/plain"
            )

    def test_owner_secret(self):
        """A drive reads the Secrets that its manifest names as the plugin's owner, and names a missing one."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_drive_owner_secret")
        drive = cloud_drive(self.plugin_data_of(plugin))
        self.assertEqual(drive.owner_secret(CLIENT_SECRET_NAME, "client secret"), CLIENT_SECRET)
        with self.assertRaises(SmarterCloudDriveError) as raised:
            drive.owner_secret("test_no_such_secret", "client secret")
        self.assertIn("test_no_such_secret", str(raised.exception))

    def test_defaults(self):
        """A drive that redirects doesn't stream, one that lists at once has no children, and neither has an email."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_drive_defaults")
        drive = FolderDrive(self.plugin_data_of(plugin))
        with self.assertRaises(SmarterCloudDriveError):
            drive.download_url("x")
        with self.assertRaises(SmarterCloudDriveError):
            drive.stream("x")
        self.assertIsNone(drive.service_account_email())
        self.assertIsNone(FolderDrive.oauth_endpoints(drive.plugin_data))
        with self.assertRaises(NotImplementedError):
            DropboxDrive(drive.plugin_data).children(self.http.client(), "root", "")

    def test_walk_stops_at_its_caps(self):
        """The walk stops at the most folders, and at the most files."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_drive_walk")
        drive = FolderDrive(self.plugin_data_of(plugin))
        with mock.patch(f"{BASE}.MAX_DRIVE_FOLDERS", 3), mock.patch(f"{BASE}.logger") as logger:
            files = drive.list_files()
        self.assertEqual([remote_file.key for remote_file in files], ["file.pdf", "sub/file.pdf", "sub/sub/file.pdf"])
        logger.warning.assert_called_once()
        with mock.patch(f"{BASE}.MAX_REMOTE_FILES", 2):
            files = drive.list_files()
        self.assertEqual(len(files), 2)
