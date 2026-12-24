"""Test PluginToolkit, which answers the LLM's calls of plugins' functions."""

from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.llmtool.plugin import toolkit as module
from smarter.apps.backoffice.llmtool.plugin.toolkit import PluginToolkit
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.core.account.models import UserProfile
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.unittest.base_classes import SmarterTestBase

PLUGIN_PREFIX = smarter_settings.function_calling_identifier_prefix
FUNCTION_NAME = f"{PLUGIN_PREFIX}_0000000016"


class TestPluginToolkit(SmarterTestBase):
    """A plugin's function names its plugin, which the toolkit finds, names, budgets, runs and caches."""

    def setUp(self):
        super().setUp()
        self.user_profile = MagicMock(spec=UserProfile)
        self.toolkit = PluginToolkit(user_profile=self.user_profile)
        self.plugin_meta = MagicMock(record_locator="pluginmeta-16")
        self.plugin_meta.name = "stackademy_sql"

    def find_plugin_meta(self, plugin_meta=None, side_effect=None):
        """Patch the lookup of a PluginMeta by its id."""
        if plugin_meta is None and side_effect is None:
            plugin_meta = self.plugin_meta
        patcher = patch.object(
            module.PluginMeta, "get_cached_object", return_value=plugin_meta, side_effect=side_effect
        )
        get = patcher.start()
        self.addCleanup(patcher.stop)
        return get

    def test_the_account_follows_from_the_user_profile(self):
        """AccountMixin sets the account and the user from the user profile, so the three always agree."""
        self.assertIs(self.toolkit.account, self.user_profile.account)
        self.assertIs(self.toolkit.user, self.user_profile.user)

    def test_owns(self):
        self.assertTrue(self.toolkit.owns(FUNCTION_NAME))
        self.assertFalse(self.toolkit.owns("ext_weather_get_weather"))

    def test_the_plugin_meta_of_a_function(self):
        """The id at the end of the name finds the PluginMeta; a name without one, or with an unknown one, finds none."""
        get = self.find_plugin_meta()
        self.assertIs(self.toolkit.plugin_meta_for(FUNCTION_NAME), self.plugin_meta)
        get.assert_called_once_with(pk=16)
        self.assertIsNone(self.toolkit.plugin_meta_for(f"{PLUGIN_PREFIX}_not_a_number"))
        get.side_effect = module.PluginMeta.DoesNotExist
        self.assertIsNone(self.toolkit.plugin_meta_for(FUNCTION_NAME))

    def test_display_name(self):
        """A plugin is named by its PluginMeta, and keeps its function's name when it can't be found."""
        self.find_plugin_meta()
        self.assertEqual(self.toolkit.display_name(FUNCTION_NAME), "stackademy_sql")
        self.assertEqual(self.toolkit.display_name(f"{PLUGIN_PREFIX}_not_a_number"), f"{PLUGIN_PREFIX}_not_a_number")

    def test_budget_resource(self):
        self.find_plugin_meta()
        self.assertEqual(self.toolkit.budget_resource(FUNCTION_NAME), "pluginmeta-16")
        self.assertIsNone(self.toolkit.budget_resource(f"{PLUGIN_PREFIX}_not_a_number"))

    def test_a_plugin_call_needs_the_plugin_and_a_user_profile(self):
        """Each is checked when a plugin is called, before the plugin is loaded."""
        self.find_plugin_meta(side_effect=module.PluginMeta.DoesNotExist)
        with self.assertRaises(SmarterConfigurationError):
            self.toolkit.plugin_for(FUNCTION_NAME)
        self.find_plugin_meta()
        with self.assertRaises(SmarterConfigurationError):
            PluginToolkit().plugin_for(FUNCTION_NAME)

    def test_a_plugin_that_cannot_be_loaded(self):
        self.find_plugin_meta()
        with patch.object(module, "PluginController", return_value=MagicMock(plugin=None)):
            with self.assertRaises(SmarterConfigurationError):
                self.toolkit.plugin_for(FUNCTION_NAME)

    def test_answer(self):
        """The plugin's response is the result, which names the plugin and records its PluginMeta."""
        self.find_plugin_meta()
        plugin = MagicMock()
        plugin.tool_call_fetch_plugin_response.return_value = "rows"
        with (
            patch.object(module, "PluginController", return_value=MagicMock(plugin=plugin)) as controller,
            patch.object(module, "PluginMetaSerializer", return_value=MagicMock(data={"id": 16})),
        ):
            result = self.toolkit.answer(FUNCTION_NAME, {"course": "CS210"})
        controller.assert_called_once_with(user_profile=self.user_profile, plugin_meta=self.plugin_meta)
        self.assertEqual(plugin.params, {"course": "CS210"})
        plugin.tool_call_fetch_plugin_response.assert_called_once_with({"course": "CS210"})
        self.assertEqual(result.output, "rows")
        self.assertIs(result.plugin, plugin)
        self.assertEqual(result.record, {_InternalKeys.SMARTER_PLUGIN_KEY: {"id": 16}})
        # the harness charges a plugin's call as a plugin's, to the plugin and its connection.
        self.assertEqual(result.resource_locators, [])

    def test_cacheable(self):
        """A plugin's response is cacheable unless it sends anything but GET, or belongs to one chat session."""
        get_plugin = MagicMock(plugin_data=MagicMock(method="get"))
        post_plugin = MagicMock(plugin_data=MagicMock(method="POST"))
        sql_plugin = MagicMock(plugin_data=MagicMock(spec=[]))
        file_library_plugin = MagicMock(answer_is_cacheable=False, plugin_data=MagicMock(spec=[]))
        cases = [
            (get_plugin, True),
            (sql_plugin, True),
            (post_plugin, False),
            (file_library_plugin, False),
            (None, False),
        ]
        for plugin, expected in cases:
            with self.subTest(plugin=plugin):
                result = ToolCallAnswer(output="rows", plugin=plugin)
                self.assertEqual(self.toolkit.cacheable(FUNCTION_NAME, result), expected)
