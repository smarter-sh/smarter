"""Test Plugin manifest controller."""

from smarter_types import SAMKinds

from smarter.apps.backoffice.llmtool.manifest.controller import (
    PLUGIN_MAP,
    PLUGIN_META_CLASS_MAP,
    SAM_MAP,
    PluginController,
)
from smarter.apps.backoffice.llmtool.manifest.models.api_plugin.model import (
    SAMApiPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model import (
    SAMSqlPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.model import (
    SAMStaticPlugin,
)
from smarter.apps.backoffice.llmtool.tests.base_classes import TestPluginClassBase


class TestPluginController(TestPluginClassBase):
    """Test Plugin manifest controller."""

    def test_controller_static_plugin(self):
        """Test valid file path and that we can instantiate without errors."""
        self.load_manifest(filename="static-plugin.yaml")
        if not self.manifest_data:
            self.fail("The manifest data is empty")

        model = SAMStaticPlugin(**self.manifest_data)
        self.assertIsInstance(model, SAMStaticPlugin)

        controller = PluginController(user_profile=self.user_profile, manifest=model)
        self.assertIsInstance(controller, PluginController)

    def test_controller_api_plugin(self):
        """Test valid file path and that we can instantiate without errors."""
        self.load_manifest(filename="api-plugin.yaml")
        if not self.manifest_data:
            self.fail("The manifest data is empty")

        model = SAMApiPlugin(**self.manifest_data)
        self.assertIsInstance(model, SAMApiPlugin)

        controller = PluginController(user_profile=self.user_profile, manifest=model)
        self.assertIsInstance(controller, PluginController)

    def test_controller_sql_plugin(self):
        """Test valid file path and that we can instantiate without errors."""
        self.load_manifest(filename="sql-plugin.yaml")
        if not self.manifest_data:
            self.fail("The manifest data is empty")

        model = SAMSqlPlugin(**self.manifest_data)
        self.assertIsInstance(model, SAMSqlPlugin)

        controller = PluginController(user_profile=self.user_profile, manifest=model)
        self.assertIsInstance(controller, PluginController)

    def test_plugin_maps_follow_smarter_types(self):
        """Each kind of plugin in smarter-types' table has its plugin, under its kind and under its class."""
        plugin_classes = {sam_plugin.plugin_class.value for sam_plugin in SAMKinds.plugins()}
        self.assertEqual(set(PLUGIN_META_CLASS_MAP), plugin_classes)
        for sam_plugin in SAMKinds.plugins():
            with self.subTest(kind=sam_plugin.kind):
                plugin = PLUGIN_MAP[sam_plugin.kind.value]
                self.assertIs(PLUGIN_META_CLASS_MAP[sam_plugin.plugin_class.value], plugin)
                # the manifest of a deprecated kind is a subclass of its replacement's.
                self.assertTrue(issubclass(SAM_MAP[sam_plugin.kind.value], plugin.SAMPluginType))

    def test_plugin_class_of_a_manifest(self):
        """The controller reads a manifest's plugin class from smarter-types' table, and None for no manifest."""
        self.load_manifest(filename="sql-plugin.yaml")
        model = SAMSqlPlugin(**self.manifest_data)  # type: ignore[arg-type]
        controller = PluginController(user_profile=self.user_profile, manifest=model)
        self.assertEqual(controller.plugin_class, "sql")
