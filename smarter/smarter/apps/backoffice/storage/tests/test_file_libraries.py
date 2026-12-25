"""Test FileLibraryPlugins that find, save and delete an app's own files, with the private bucket in memory."""

from pathlib import Path
from unittest.mock import patch

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.model import (
    SAMFileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.file.app_files import UNAVAILABLE
from smarter.apps.backoffice.llmtool.plugin.file.file_library import FileLibraryPlugin
from smarter.apps.backoffice.storage import files
from smarter.apps.backoffice.storage.exceptions import AppStorageRefusedError
from smarter.apps.backoffice.storage.manifest.brokers.file_store import (
    SAMFileStoreBroker,
)
from smarter.apps.backoffice.storage.models import FileStore
from smarter.common.exceptions import SmarterValueError
from smarter.lib.manifest.broker.error_classes import SAMBrokerNotFoundError
from smarter.lib.typing import SmarterDictType

from .base_classes import TestStorageBase

DATA = Path(__file__).parent / "data"


class TestFileLibraries(TestStorageBase):
    """An app finds its files with one plugin, saves them with another, and deletes them with a third."""

    def setUp(self):
        super().setUp()
        self.file_store = self.new_file_store()
        self.find = self.new_plugin("read")
        self.save = self.new_plugin("write")
        self.delete = self.new_plugin("delete")

    def new_plugin(self, access: str, file_store: str = "") -> FileLibraryPlugin:
        """Create a plugin of the FileStore, which does one thing with its files."""
        data = self.get_readonly_yaml_file(str(DATA / "documents.yaml"))
        assert isinstance(data, dict)
        name = f"test_documents_{access}"
        data["metadata"]["name"] = name
        source = {"name": file_store or self.file_store.name, "access": access}
        data["spec"]["fileLibraryData"]["source"] = {"fileStore": source}
        plugins = PluginMeta.objects.filter(user_profile=self.non_admin_user_profile, name=name)
        self.addCleanup(plugins.delete)
        return FileLibraryPlugin(manifest=SAMFileLibraryPlugin(**data), user_profile=self.non_admin_user_profile)

    def found(self) -> list[str]:
        """Return the paths of the files that the LLM finds."""
        described = self.find.tool_call_fetch_plugin_response({})
        assert isinstance(described, list)
        return sorted(f"{one['folder']}/{one['name']}" for one in described)

    def saved(self, path: str = "forms/visit-7.txt", content: object = "Ana, 9:00") -> SmarterDictType:
        """Save a file, as the LLM does."""
        answer = self.save.tool_call_fetch_plugin_response({"path": path, "content": content})
        assert isinstance(answer, dict)
        return answer

    def test_a_file_is_saved_found_replaced_and_deleted(self):
        folder = self.file_store.folder
        key = f"{folder}/forms/visit-7.txt"
        kept = f"{files.deleted_folder_of(str(folder))}/forms/visit-7.txt"
        self.assertEqual(self.saved(), {"saved": "forms/visit-7.txt", "replaced": False})
        self.assertEqual(self.found(), ["forms/visit-7.txt"])
        self.assertEqual(self.objects[key].content_type, "text/plain")

        self.assertEqual(self.saved(content="Ana, 10:00")["replaced"], True)
        self.assertEqual(self.objects[key].content, b"Ana, 10:00")
        self.assertEqual(self.objects[kept].content, b"Ana, 9:00")

        answer = self.delete.tool_call_fetch_plugin_response({"path": "forms/visit-7.txt"})
        self.assertEqual(answer, {"deleted": "forms/visit-7.txt"})
        self.assertNotIn(key, self.objects)
        self.assertEqual(self.objects[kept].content, b"Ana, 10:00")
        self.assertEqual(self.found(), [])

    def test_a_link_downloads_the_file(self):
        self.saved()
        url = self.find.download_url("forms/visit-7.txt")
        self.assertIn(f"{self.file_store.folder}/forms/visit-7.txt", url)
        self.assertIn("filename=visit-7.txt", url)

    def test_a_file_that_does_not_fit_is_refused(self):
        self.saved("a.txt", "a" * 600_000)
        FileStore.objects.filter(pk=self.file_store.pk).update(limit_mb=1)
        self.assertIn("doesn't fit", self.saved("b.txt", "b" * 600_000)["error"])
        self.assertEqual(self.found(), ["/a.txt"])
        # a file makes room for the one that replaces it.
        self.assertEqual(self.saved("a.txt", "c" * 900_000)["replaced"], True)

    def test_what_is_refused(self):
        for path in ("", "../other/file.txt", "a//b.txt", "a/./b.txt", "a\\b.txt", "a\n.txt", "x" * 600 + ".txt"):
            with self.subTest(path=path[:20]):
                self.assertIn("plain one", self.saved(path)["error"])
        self.assertIn("aren't allowed", self.saved("page.html")["error"])
        self.assertIn("must be text", self.saved(content=None)["error"])
        missing = self.delete.tool_call_fetch_plugin_response({"path": "none.txt"})
        assert isinstance(missing, dict)
        self.assertIn("There is no file none.txt", missing["error"])
        self.assertEqual(self.objects, {})

    def test_the_storage_fails(self):
        """The LLM learns that nothing changed, and never the storage's own error."""
        self.provider.storage.fail = "the bucket's name"
        self.assertEqual(self.saved(), {"error": UNAVAILABLE})
        self.assertEqual(self.found(), [])

    def test_a_deleted_file_store(self):
        self.saved()
        FileStore.objects.filter(pk=self.file_store.pk).update(status=FileStore.StatusChoices.DELETED)
        self.assertIn("it is deleted", self.saved()["error"])
        self.file_store.delete()
        self.assertIn("was deleted", self.saved()["error"])
        with self.assertRaises(AppStorageRefusedError):
            self.find.download_url("forms/visit-7.txt")

    def test_each_plugin_has_the_function_that_it_needs(self):
        expected = {self.find: ["match", "count"], self.save: ["path", "content"], self.delete: ["path"]}
        for plugin, names in expected.items():
            with self.subTest(plugin=plugin.name):
                tool = plugin.custom_tool
                assert tool is not None
                self.assertEqual(list(tool["function"]["parameters"]["properties"]), names)

    def test_the_manifest_round_trips(self):
        manifest = self.save.to_json()
        assert manifest is not None
        source = SAMFileLibraryPlugin(**manifest).spec.fileLibraryData.source.fileStore
        assert source is not None
        self.assertEqual((source.name, source.access), (self.file_store.name, "write"))

    def test_only_the_owners_file_store(self):
        with self.assertRaises(SAMBrokerNotFoundError):
            self.new_plugin("read", file_store="someone_elses")
        plugin_data = PluginDataFileLibrary.objects.get(plugin=self.save.plugin_meta)
        plugin_data.source = "platform"
        plugin_data.prefix = "stackademy/"
        with self.assertRaisesRegex(SmarterValueError, "Only the files of a FileStore"):
            plugin_data.validate()

    def test_the_file_store_is_in_use(self):
        """The FileStore can't be deleted while a plugin uses it, and each answer counts as a use."""
        self.assertTrue(SAMFileStoreBroker.has_dependents(self.file_store))
        FileStore.objects.filter(pk=self.file_store.pk).update(last_used_at=None)
        with patch("smarter.apps.backoffice.storage.receivers.queue_record_storage_use") as queue:
            self.saved()
        queue.assert_called_once_with("FileStore", self.file_store.pk)
