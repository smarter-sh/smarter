"""Test :mod:`smarter.apps.core.platform.app_config`, the base class of every Smarter app's AppConfig."""

from unittest.mock import patch

from django.apps import AppConfig, apps

from smarter.apps.core.platform.app_config import (
    SmarterAppConfig,
    all_tool_locator_prefixes,
)
from smarter.apps.core.platform.sam.apps import (
    SAM_APPS,
    app_env_name,
    app_label,
    app_setting,
)
from smarter.apps.core.platform.sam.tests.flags import disabled_sam_apps
from smarter.lib.manifest.record_locator import models_by_record_locator_prefix
from smarter.lib.unittest.base_classes import SmarterTestBase

SMARTER_APPS_MODULE = "smarter.apps.core.platform.app_config"


def smarter_app_configs() -> list[AppConfig]:
    """Return the AppConfig of every installed Smarter app."""
    configs = []
    for app_config in apps.get_app_configs():
        if app_config.name.startswith("smarter."):
            configs.append(app_config)
    return configs


class TestSmarterAppConfig(SmarterTestBase):
    """
    Test that every Smarter app uses SmarterAppConfig, and that ``ready()`` follows the app's feature flag.

    An enabled app imports its modules, e.g. its receivers, and logs that it is ready; a disabled one imports nothing.
    The first tests examine the installed apps' real configurations. The others call ``ready()`` with
    ``importlib.import_module`` patched, so that nothing is imported twice.
    """

    def test_every_smarter_app_has_its_own_config(self):
        """
        Test that Django uses each app's own AppConfig, not a plain AppConfig.

        Django falls back to a plain AppConfig, silently, when an apps.py holds more than one AppConfig
        subclass, e.g. when it imports SmarterAppConfig by name. Its ready() would then do nothing.
        """
        configs = smarter_app_configs()
        self.assertGreaterEqual(len(configs), 20)
        for app_config in configs:
            with self.subTest(app=app_config.label):
                self.assertIsInstance(app_config, SmarterAppConfig)
                self.assertIsNot(type(app_config), SmarterAppConfig)
                self.assertTrue(str(app_config.verbose_name).startswith("Smarter "))

    def test_all_tool_locator_prefixes(self):
        """The usage reports find a tool call's charge by the prefixes that the apps of the tools declare."""
        self.assertCountEqual(all_tool_locator_prefixes(), ["pluginmeta", "extension", "mcpclient", "vectorsearch"])

    def test_tool_locator_prefixes_belong_to_models(self):
        """Every prefix is that of a model's record locators, so that a renamed model can't leave it stale."""
        for prefix in all_tool_locator_prefixes():
            with self.subTest(prefix=prefix):
                self.assertIn(prefix, models_by_record_locator_prefix())

    def test_every_sam_app_has_its_flag(self):
        """Test that each SAM app's AppConfig names its feature flag, and the core apps have none."""
        flags = {}
        for sam_app in SAM_APPS:
            flags[app_label(sam_app)] = app_setting(sam_app)
        for app_config in smarter_app_configs():
            with self.subTest(app=app_config.label):
                self.assertEqual(app_config.enabled_setting, flags.get(app_config.label))  # type: ignore[attr-defined]

    def test_ready_modules_exist(self):
        """Test that each app's ready modules can be imported."""
        for app_config in smarter_app_configs():
            for module in app_config.ready_modules:  # type: ignore[attr-defined]
                module_name = app_config.ready_module_name(module)  # type: ignore[attr-defined]
                with self.subTest(module=module_name):
                    self.assertTrue(module_name.startswith("smarter."))

    def test_enabled(self):
        """Test that an enabled app imports its modules and logs that it is ready."""
        app_config = apps.get_app_config("guardrail")
        with patch("importlib.import_module") as import_module:
            with self.assertLogs(SMARTER_APPS_MODULE, level="DEBUG") as logs:
                app_config.ready()
        imported = [call.args[0] for call in import_module.call_args_list]
        self.assertEqual(
            imported, ["smarter.apps.backoffice.guardrail.receivers", "smarter.apps.backoffice.guardrail.signals"]
        )
        output = "\n".join(logs.output)
        self.assertIn("Smarter Guardrail app is", output)
        self.assertNotIn("NOT_READY", output)

    def test_disabled(self):
        """Test that a disabled SAM app imports nothing, and logs how to enable it."""
        for sam_app in SAM_APPS:
            app_config = apps.get_app_config(app_label(sam_app))
            with self.subTest(app=sam_app.name):
                with disabled_sam_apps(app_setting(sam_app), modules=(SMARTER_APPS_MODULE,)):
                    with patch("importlib.import_module") as import_module:
                        with self.assertLogs(SMARTER_APPS_MODULE, level="INFO") as logs:
                            app_config.ready()
                import_module.assert_not_called()
                output = "\n".join(logs.output)
                self.assertIn(f"{app_env_name(sam_app)}=true", output)

    def test_core_app_is_always_enabled(self):
        """Test that a core app, which has no flag, is enabled."""
        app_config = apps.get_app_config("account")
        self.assertTrue(app_config.is_enabled())  # type: ignore[attr-defined]

    def test_on_ready(self):
        """Test that ready() calls the app's on_ready(), once its modules are imported."""
        app_config = apps.get_app_config("prompt")
        with patch.object(app_config, "on_ready") as on_ready:
            app_config.ready()
        on_ready.assert_called_once_with()
