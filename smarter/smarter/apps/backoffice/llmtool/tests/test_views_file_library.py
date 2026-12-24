"""
Test :class:`smarter.apps.backoffice.llmtool.views.file_library.FileLibraryFileView`, the link that opens a file.

The bucket's plugin is the FileLibraryPlugin fixture of the plugin tests, ``plugin/tests/data/file-library-plugin.yaml``,
and its bucket is the in-memory provider's remote storage, so no AWS account is reached. The cloud drives' plugins are
those of the drives' tests, ``plugin/drives/tests/data``, whose requests a fake http client answers.
"""

import secrets
from http import HTTPStatus
from typing import Optional
from unittest import mock

import httpx2
from cache_results import lazy_cache
from django.core import signing
from django.http import StreamingHttpResponse
from django.test import Client

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const import (
    DOWNLOAD_SECONDS,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.model import (
    SAMFileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.file.drives.dropbox import (
    DROPBOX_API,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.onedrive import (
    GRAPH_API,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.streaming import (
    MAX_STREAMED_FILE_BYTES,
)
from smarter.apps.backoffice.llmtool.plugin.file.drives.tests.base_classes import (
    DriveTestBase,
    json_response,
)
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    FileLibraryPlugin,
    FileLink,
)
from smarter.apps.backoffice.llmtool.plugin.tests.base_classes import (
    PluginTestBase,
    get_test_data,
)
from smarter.apps.backoffice.prompt.models import FileEvent, Prompt
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.django.shortcuts import reverse
from smarter.lib.unittest.base_classes import SmarterTestBase

INFRASTRUCTURE = "smarter.apps.backoffice.llmtool.plugin.file.file_library.infrastructure"
"""The infrastructure facade, as the plugin's module imported it: the tests replace it with the in-memory provider's."""
VIEW_LOGGER = "smarter.apps.backoffice.llmtool.views.file_library"
KEY = "slides/week-1.pdf"


class TestFileLibraryFileView(PluginTestBase):
    """Opening a link records the open in its chat session, then redirects to a short-lived url of the file."""

    sql_fixtures = False
    api_fixtures = False

    plugin: FileLibraryPlugin
    llmclient: LLMClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        manifest = SAMFileLibraryPlugin(**get_test_data("file-library-plugin.yaml"))
        cls.plugin = FileLibraryPlugin(manifest=manifest, user_profile=cls.user_profile)
        cls.llmclient = LLMClient.objects.create(
            name=f"test_views_file_library_{cls.hash_suffix}", user_profile=cls.user_profile
        )

    @classmethod
    def tearDownClass(cls):
        Prompt.objects.filter(llmclient=cls.llmclient).delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        lazy_cache.clear()
        self.provider = InMemoryProvider()
        self.storage = self.provider.remote_storage
        infrastructure = mock.MagicMock(ready=True, remote_storage=self.storage)
        patcher = mock.patch(INFRASTRUCTURE, infrastructure)
        patcher.start()
        self.addCleanup(patcher.stop)
        plugin_data = PluginDataFileLibrary.objects.get(plugin_id=self.plugin.id)
        self.storage.add_file(plugin_data.remote_bucket, KEY)
        self.prompt = Prompt.objects.create(
            session_key=f"test_views_file_library_{secrets.token_urlsafe(16)}",
            llmclient=self.llmclient,
            user_profile=self.user_profile,
            url="https://www.example.com/course",
            ip_address="192.1.1.1",
            user_agent="unit test",
        )
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)
        self.client = Client()

    def path(self, link: FileLink) -> str:
        """The link's path on the platform."""
        return reverse("file_library_file_view", kwargs={"token": link.token()})

    def link(self, key: str = KEY, in_chat_session: bool = True) -> FileLink:
        """A link to a file of the fixture's plugin, in the test's chat session unless in_chat_session is False."""
        chat_session_id: Optional[int] = None
        if in_chat_session:
            chat_session_id = self.prompt.id
        assert self.plugin.id is not None
        return FileLink(plugin_id=self.plugin.id, key=key, chat_session_id=chat_session_id)

    def opened(self) -> list[str]:
        """The keys that were recorded as opened in the test's chat session."""
        events = FileEvent.objects.filter(prompt=self.prompt, event=FileEvent.Events.OPENED)
        return [event.key for event in events]

    def test_opens_the_file(self):
        """A link records the open, then redirects to a url that downloads the file for a few minutes."""
        response = self.client.get(self.path(self.link()))
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        location = response["Location"]
        self.assertTrue(
            location.startswith("https://remote-storage.memory.example/acme-course-files/slides/week-1.pdf")
        )
        self.assertIn(f"expires_in={DOWNLOAD_SECONDS}", location)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertEqual(self.opened(), [KEY])

    def test_opens_a_link_made_outside_a_chat(self):
        """A link made outside a chat session, e.g. in the workbench's test of a tool, opens, and records nothing."""
        response = self.client.get(self.path(self.link(in_chat_session=False)))
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertFalse(FileEvent.objects.filter(plugin_id=self.plugin.id, event=FileEvent.Events.OPENED).exists())

    def test_never_logs_the_url(self):
        """The url to which a link redirects is a credential, so the view never logs it."""
        with self.assertLogs(VIEW_LOGGER, level="DEBUG") as logs:
            response = self.client.get(self.path(self.link()))
        self.assertNotIn("remote-storage.memory.example", " ".join(logs.output))
        self.assertEqual(response.status_code, HTTPStatus.FOUND)

    def test_refuses_a_link_that_smarter_did_not_sign(self):
        """A token that isn't Smarter's, or was changed, is not found."""
        forged = signing.dumps({"p": self.plugin.id, "k": KEY, "s": self.prompt.id}, salt="another salt")
        for token in (forged, self.link().token()[:-2] + "xx", "nonsense"):
            response = self.client.get(reverse("file_library_file_view", kwargs={"token": token}))
            self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, token)
        self.assertEqual(self.opened(), [])

    def test_refuses_a_file_that_the_filters_do_not_permit(self):
        """A link to a file outside the plugin's prefix or filters is not found, even if it was signed."""
        for key in ("handouts/week-1.pdf", "slides/notes.txt"):
            response = self.client.get(self.path(self.link(key=key)))
            self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, key)

    def test_refuses_a_link_to_a_deleted_chat_session(self):
        """A link stops working when its chat session is deleted."""
        link = self.link()
        Prompt.objects.filter(pk=self.prompt.pk).delete()
        response = self.client.get(self.path(link))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_refuses_a_link_to_another_kind_of_plugin(self):
        """A link that names a plugin that isn't a FileLibraryPlugin is not found."""
        other = PluginMeta.objects.exclude(plugin_class="filelibrary").first()
        if other is None:
            self.skipTest("no other plugin exists")
        link = FileLink(plugin_id=other.id, key=KEY, chat_session_id=self.prompt.id)
        response = self.client.get(self.path(link))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_storage_failure(self):
        """When the storage can't make a url, the link answers 502, and records no open."""
        self.storage.fail = "AccessDenied"
        with self.assertLogs(VIEW_LOGGER, level="WARNING"):
            response = self.client.get(self.path(self.link()))
        self.assertEqual(response.status_code, HTTPStatus.BAD_GATEWAY)
        self.assertEqual(response.content.decode(), "This file is not available right now.")
        self.assertEqual(self.opened(), [])


class TestFileLibraryDriveFileView(DriveTestBase):
    """A cloud drive's link redirects to the drive's own url, e.g. Dropbox's, or streams the file, e.g. OneDrive's."""

    llmclient: LLMClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_views_file_library_drive_{cls.hash_suffix}", user_profile=cls.user_profile
        )

    @classmethod
    def tearDownClass(cls):
        Prompt.objects.filter(llmclient=cls.llmclient).delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.prompt = Prompt.objects.create(
            session_key=f"test_views_file_library_drive_{secrets.token_urlsafe(16)}",
            llmclient=self.llmclient,
            user_profile=self.user_profile,
            url="https://www.example.com/course",
            ip_address="192.1.1.1",
            user_agent="unit test",
        )
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)
        self.client = Client()

    def open(self, plugin: FileLibraryPlugin, key: str, file_id: Optional[str], content_type: Optional[str] = None):
        """Open a link to a file of a drive's plugin, in the test's chat session."""
        assert plugin.id is not None
        link = FileLink(
            plugin_id=plugin.id, key=key, chat_session_id=self.prompt.id, file_id=file_id, content_type=content_type
        )
        response = self.client.get(reverse("file_library_file_view", kwargs={"token": link.token()}))
        return response

    def opened(self) -> list[str]:
        """The keys that were recorded as opened in the test's chat session."""
        events = FileEvent.objects.filter(prompt=self.prompt, event=FileEvent.Events.OPENED)
        return [event.key for event in events]

    def onedrive_plugin(self) -> FileLibraryPlugin:
        """An authorized OneDrive plugin."""
        plugin = self.new_drive_plugin("onedrive-plugin.yaml", "test_views_file_library_onedrive")
        self.authorize(plugin)
        return plugin

    def test_dropbox_redirects(self):
        """A Dropbox link records the open, then redirects to Dropbox's temporary link."""
        plugin = self.new_drive_plugin("dropbox-plugin.yaml", "test_views_file_library_dropbox")
        self.authorize(plugin)
        temporary = "https://content.dropboxapi.example/t/abc"
        self.http.route("POST", f"{DROPBOX_API}/files/get_temporary_link", json_response({"link": temporary}))
        response = self.open(plugin, "Week-1.pdf", "id:abc")
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response["Location"], temporary)
        self.assertEqual(self.opened(), ["Week-1.pdf"])

    def test_onedrive_streams(self):
        """A OneDrive link records the open, then streams the file, shown in the browser for a PDF."""
        plugin = self.onedrive_plugin()
        item_url = f"{GRAPH_API}/me/drive/items/item-week-1"
        details = {"name": "Week 1.pdf", "size": 9, "file": {"mimeType": "application/pdf"}}
        self.http.route("GET", item_url, json_response(details))
        self.http.route("GET", f"{item_url}/content", httpx2.Response(200, content=b"%PDF-1.7\n"))
        response = self.open(plugin, "Week 1.pdf", "item-week-1", "application/pdf")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        assert isinstance(response, StreamingHttpResponse)
        self.assertEqual(response.getvalue(), b"%PDF-1.7\n")
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Content-Disposition"], 'inline; filename="Week 1.pdf"')
        self.assertEqual(response["Content-Length"], "9")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("Content-Security-Policy", response)
        self.assertEqual(self.opened(), ["Week 1.pdf"])

    def test_active_content_is_saved_in_a_sandbox(self):
        """A type that can run a script, e.g. HTML, is saved rather than shown, in a sandbox."""
        plugin = self.onedrive_plugin()
        item_url = f"{GRAPH_API}/me/drive/items/item-page"
        self.http.route("GET", item_url, json_response({"name": "page.html", "file": {"mimeType": "text/html"}}))
        self.http.route("GET", f"{item_url}/content", httpx2.Response(200, content=b"<script></script>"))
        response = self.open(plugin, "page.html", "item-page", "text/html")
        self.assertTrue(response["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(response["Content-Security-Policy"], "sandbox")
        response.close()

    def test_too_large(self):
        """A file larger than the cap answers 413, and isn't recorded as opened."""
        plugin = self.onedrive_plugin()
        item_url = f"{GRAPH_API}/me/drive/items/item-video"
        too_large = MAX_STREAMED_FILE_BYTES + 1
        self.http.route("GET", item_url, json_response({"name": "Video.mp4", "size": too_large, "file": {}}))
        response = self.open(plugin, "Video.mp4", "item-video")
        self.assertEqual(response.status_code, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        self.assertIn(b"Open it in the drive", response.content)
        self.assertEqual(self.opened(), [])

    def test_drive_failure(self):
        """A file that the drive can't send answers 502, and isn't recorded as opened."""
        plugin = self.onedrive_plugin()
        response = self.open(plugin, "Gone.pdf", "item-gone")
        self.assertEqual(response.status_code, HTTPStatus.BAD_GATEWAY)
        self.assertEqual(self.opened(), [])

    def test_link_without_a_file_id(self):
        """A link to a drive's file that names no file id is refused."""
        plugin = self.onedrive_plugin()
        response = self.open(plugin, "Week-1.pdf", None)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)


class TestFileLibraryFileViewRoute(SmarterTestBase):
    """The view is routed at /files/<token>/ on the platform's own urlconf."""

    def test_route(self):
        """The link's path is /files/<token>/."""
        self.assertEqual(reverse("file_library_file_view", kwargs={"token": "abc"}), "/files/abc/")
