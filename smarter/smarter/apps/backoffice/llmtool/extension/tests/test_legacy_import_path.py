"""Tests of smarter.apps.llmtool, the Extension api's import path from before the apps were grouped."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from smarter.apps.backoffice.llmtool import extension
from smarter.apps.backoffice.llmtool.extension import loader
from smarter.apps.backoffice.llmtool.extension import testing as extension_testing
from smarter.apps.backoffice.llmtool.extension.archive import ExtensionArchive
from smarter.apps.llmtool import extension as legacy_extension
from smarter.apps.llmtool.extension import testing as legacy_testing
from smarter.lib.unittest.base_classes import SmarterTestBase

from .mixins import fixture_archive


class TestLegacyImportPath(SmarterTestBase):
    """The published extensions import from smarter.apps.llmtool.extension, which must keep working."""

    def setUp(self):
        super().setUp()
        self.directory = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.root = patch.object(loader, "extensions_root", return_value=Path(self.directory.name))
        self.root.start()

    def tearDown(self):
        self.root.stop()
        self.directory.cleanup()
        loader.unload("legacy")
        super().tearDown()

    def test_same_objects(self):
        """Every name of the old path is the very object of the new one, so isinstance and subclassing agree."""
        for name in extension.__all__:
            self.assertIs(getattr(legacy_extension, name), getattr(extension, name))
        self.assertEqual(sorted(legacy_extension.__all__), sorted(extension.__all__))

    def test_same_testing_helpers(self):
        """The test helpers that extensions' own tests import are also the same objects."""
        for name in extension_testing.__all__:
            self.assertIs(getattr(legacy_testing, name), getattr(extension_testing, name))

    def test_load_extension_that_imports_the_old_path(self):
        """An extension written against smarter.apps.llmtool is imported, and its tool runs."""
        archive = ExtensionArchive(fixture_archive("legacy"))
        loaded = loader.load_archive(archive)
        self.assertEqual(sorted(loaded.tools), ["hello"])
        tool_class = loaded.tools["hello"]
        self.assertTrue(issubclass(tool_class, extension.SmarterExtensionTool))
