# pylint: disable=wrong-import-position
"""
Test :mod:`smarter.apps.backoffice.llmtool.receivers`, the package and each of its modules.

Most receivers only log. Their logger is replaced with a mock, so that these
tests can verify what each receiver logs regardless of the waffle switches
that enable receiver logging.
"""

from types import SimpleNamespace
from unittest import mock

from smarter.apps.backoffice.llmtool import receivers, signals
from smarter.apps.backoffice.llmtool.models import PluginMeta, PluginSelectorHistory
from smarter.apps.backoffice.llmtool.receivers.utils import argument_lengths
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.log_capture import WrappedLoggerCapture

from .base_classes import PluginAppTestBase, TestLLMToolQueuedTasksMixin, get_test_data

logger = logging.getSmarterLogger(__name__)

RECEIVER_MODULES = (
    receivers.api,
    receivers.extension,
    receivers.file_library,
    receivers.image_search,
    receivers.models,
    receivers.plugin,
    receivers.skill,
    receivers.sql,
    receivers.websearch,
)


# pylint: disable=too-many-public-methods
class TestPluginReceivers(PluginAppTestBase, TestLLMToolQueuedTasksMixin):
    """Test the plugin app's signal and model receivers."""

    selector_history: SmarterDictType

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selector_history = get_test_data("selector-history.yaml")

    def setUp(self):
        super().setUp()
        # every receivers module has its own logger. One capture records them all, with each
        # message's prefix, which names the receiver that logged it.
        loggers = [module.logger for module in RECEIVER_MODULES]
        self.capture = WrappedLoggerCapture(self, *loggers)

    def logged(self) -> str:
        """Return everything the receivers logged, as one string."""
        return self.capture.text()

    def logged_at_info(self) -> str:
        """Return everything the receivers logged at INFO, as one string."""
        return self.capture.text(logging.INFO)

    # -------------------------------------------------------------------------
    # plugin lifecycle signals
    # -------------------------------------------------------------------------
    def test_plugin_created(self):
        """Test the plugin_created receiver."""
        signals.plugin_created.send(sender=self.__class__, plugin=self.static_plugin)
        self.assertIn("plugin_created", self.logged())
        self.assertIn(self.static_plugin.name, self.logged())

    def test_plugin_cloned(self):
        """Test the plugin_cloned receiver."""
        signals.plugin_cloned.send(sender=self.__class__, plugin=self.static_plugin)
        self.assertIn("plugin_cloned", self.logged())
        self.assertNotIn("systemRole", self.logged())

    def test_plugin_updated(self):
        """Test the plugin_updated receiver."""
        signals.plugin_updated.send(sender=self.__class__, plugin=self.static_plugin)
        self.assertIn("plugin_updated", self.logged())

    def test_plugin_deleting(self):
        """Test the plugin_deleting receiver."""
        signals.plugin_deleting.send(
            sender=self.__class__, plugin=self.static_plugin, plugin_meta=self.static_plugin.plugin_meta
        )
        self.assertIn("plugin_deleting", self.logged())
        self.assertIn(self.static_plugin.name, self.logged())

    def test_plugin_deleted(self):
        """Test the plugin_deleted receiver."""
        signals.plugin_deleted.send(
            sender=self.__class__,
            plugin=self.static_plugin,
            plugin_meta=self.static_plugin.plugin_meta,
            plugin_name="a_deleted_plugin",
        )
        self.assertIn("a_deleted_plugin", self.logged())

    def test_plugin_called(self):
        """Test the plugin_called receiver."""
        signals.plugin_called.send(sender=self.__class__, plugin=self.static_plugin, inquiry_type="couponCodes")
        self.assertIn("couponCodes", self.logged())

    def test_plugin_responded(self):
        """Test that plugin_responded logs the response's length, and never the response."""
        response = {"name": "Willy"}
        signals.plugin_responded.send(
            sender=self.__class__, plugin=self.static_plugin, inquiry_type="contact", response=response
        )
        self.assertIn(f"characters: {receivers.response_characters(response)}", self.logged_at_info())
        self.assertNotIn("Willy", self.logged())

    def test_plugin_responded_json_string(self):
        """Test that the plugin_responded receiver never logs a response that is a JSON string."""
        response = '{"name": "Wonka"}'
        signals.plugin_responded.send(
            sender=self.__class__, plugin=self.static_plugin, inquiry_type="contact", response=response
        )
        self.assertIn(f"characters: {len(response)}", self.logged_at_info())
        self.assertNotIn("Wonka", self.logged())

    def test_plugin_responded_plain_string(self):
        """Test that the plugin_responded receiver never logs a response that is plain text."""
        signals.plugin_responded.send(
            sender=self.__class__, plugin=self.static_plugin, inquiry_type="contact", response="not json"
        )
        self.assertIn("characters: 8", self.logged_at_info())
        self.assertNotIn("not json", self.logged())

    def test_plugin_ready(self):
        """Test the plugin_ready receiver."""
        signals.plugin_ready.send(sender=self.__class__, plugin=self.static_plugin)
        self.assertIn("plugin_ready", self.logged())

    def test_broker_ready(self):
        """Test the broker_ready receiver."""
        broker = mock.MagicMock()
        broker.kind = "Plugin"
        broker.name = "a_broker"
        signals.broker_ready.send(sender=self.__class__, broker=broker)
        self.assertIn("a_broker", self.logged())
        # the message names the sender, whatever its kind.
        self.assertIn(f"{self.__class__.__name__} Plugin for a_broker is ready.", self.logged())

    # -------------------------------------------------------------------------
    # plugin_selected
    # -------------------------------------------------------------------------
    def test_plugin_selected_input_text(self):
        """Test that the plugin_selected receiver queues the selector history task, for input text."""
        kwargs = self.selector_history["input_text"]
        task = self.llmtool_tasks["create_plugin_selector_history"]
        signals.plugin_selected.send(
            sender=self.__class__,
            plugin=self.static_plugin,
            user=self.admin_user,
            input_text=kwargs["input_text"],
            search_term=kwargs["search_term"],
        )
        task.delay.assert_called_once_with(
            plugin_id=self.static_plugin.id,
            user_id=self.admin_user.id,
            input_text=kwargs["input_text"],
            messages=[],
            search_term=kwargs["search_term"],
        )
        self.assertNotIn(kwargs["input_text"], self.logged())

    def test_search_term_matched(self):
        """Test that the search_term_matched receiver logs the plugin's search term, and nothing that a person typed."""
        signals.search_term_matched.send(
            sender=self.__class__,
            prompt="my neighbor Jane sells automobiles",
            search_term="car",
            method="thesaurus",
            matched_text="automobiles",
        )
        self.assertIn("search_term: car method: thesaurus", self.logged())
        self.assertNotIn("automobiles", self.logged())
        self.assertNotIn("Jane", self.logged())

    def test_plugin_selected_messages(self):
        """Test that the plugin_selected receiver queues the selector history task, for messages."""
        kwargs = self.selector_history["messages"]
        task = self.llmtool_tasks["create_plugin_selector_history"]
        signals.plugin_selected.send(
            sender=self.__class__,
            plugin=self.static_plugin,
            user=self.admin_user,
            messages=kwargs["messages"],
            search_term=kwargs["search_term"],
        )
        task.delay.assert_called_once_with(
            plugin_id=self.static_plugin.id,
            user_id=self.admin_user.id,
            input_text=None,
            messages=kwargs["messages"],
            search_term=kwargs["search_term"],
        )

    def test_plugin_selected_without_plugin(self):
        """Test that the plugin_selected receiver does not queue the task without a plugin."""
        task = self.llmtool_tasks["create_plugin_selector_history"]
        signals.plugin_selected.send(sender=self.__class__, plugin=None, user=self.admin_user, input_text="hello")
        task.delay.assert_not_called()
        self.assertGreater(self.capture.count(logging.WARNING), 0)

    def test_plugin_selected_by_selector(self):
        """Test that a plugin's selector sends plugin_selected when the input text refers to a search term."""
        name = "test_plugin_app_receivers_selected"
        plugin = self.new_static_plugin(name)
        task = self.llmtool_tasks["create_plugin_selector_history"]
        self.assertTrue(plugin.selected(user=self.admin_user, input_text="I love a Wonka Bar"))
        task.delay.assert_called_once()
        self.assertEqual(task.delay.call_args.kwargs["plugin_id"], plugin.id)
        self.assertEqual(task.delay.call_args.kwargs["search_term"], "Wonka Bar")

    # -------------------------------------------------------------------------
    # websearch signals
    # -------------------------------------------------------------------------
    def test_websearch_searched(self):
        """Test the websearch_searched receiver."""
        signals.websearch_searched.send(
            sender=self.__class__,
            plugin=self.static_plugin,
            query="gobstoppers",
            provider="brave",
            result_count=5,
            cached=False,
        )
        self.assertIn("query characters: 11 provider: brave", self.logged())
        self.assertNotIn("gobstoppers", self.logged())

    def test_websearch_fetched(self):
        """Test the websearch_fetched receiver."""
        signals.websearch_fetched.send(
            sender=self.__class__,
            plugin=self.static_plugin,
            url="https://example.com/a",
            final_url="https://example.com/b",
            characters=1234,
            truncated=False,
            cached=True,
        )
        self.assertIn("final_url: https://example.com/...", self.logged())
        self.assertNotIn("https://example.com/b", self.logged())

    def test_websearch_failed(self):
        """Test that the websearch_failed receiver logs a warning."""
        signals.websearch_failed.send(
            sender=self.__class__,
            plugin=self.static_plugin,
            operation="fetch",
            target="https://example.com/jane",
            error="https://example.com/jane could not be read: HTTP 404.",
        )
        self.assertEqual(self.capture.count(logging.WARNING), 1)
        self.assertIn("https://example.com/... could not be read: HTTP 404.", self.logged())
        self.assertNotIn("jane", self.logged())

    # -------------------------------------------------------------------------
    # model receivers
    # -------------------------------------------------------------------------
    def test_model_created(self):
        """Test that the post_save receivers log each model that a new plugin creates."""
        self.new_static_plugin("test_plugin_app_receivers_created")
        logged = self.logged()
        self.assertIn("PluginMeta record created", logged)
        self.assertIn("PluginSelector record created", logged)
        self.assertIn("PluginPrompt record created", logged)
        self.assertIn("PluginDataStatic record created", logged)

    def test_model_updated(self):
        """Test that the post_save receivers log an updated model."""
        plugin = self.new_static_plugin("test_plugin_app_receivers_updated")
        self.capture.clear()
        plugin_meta: PluginMeta = plugin.plugin_meta  # type: ignore[assignment]
        plugin_meta.description = "An updated description."
        plugin_meta.save()
        self.assertIn("PluginMeta record updated", self.logged())

    def test_model_deleted(self):
        """Test that the pre_delete receivers log each model that a deleted plugin deletes."""
        name = "test_plugin_app_receivers_deleted"
        self.new_static_plugin(name)
        self.capture.clear()
        self.delete_plugin_by_name(name)
        logged = self.logged()
        self.assertIn("handle_plugin_meta_pre_delete()", logged)
        self.assertIn("handle_plugin_selector_pre_delete()", logged)
        self.assertIn("handle_plugin_prompt_pre_delete()", logged)
        self.assertIn("handle_plugin_data_static_pre_delete()", logged)

    def test_selector_history(self):
        """Test that the post_save and pre_delete receivers log PluginSelectorHistory."""
        plugin_selector = self.static_plugin.plugin_selector
        assert plugin_selector is not None
        history = PluginSelectorHistory.objects.create(
            plugin_selector=plugin_selector, search_term="Gobstopper", messages=[]
        )
        self.assertIn("PluginSelectorHistory created", self.logged())
        history.delete()
        self.assertIn("handle_plugin_selector_history_pre_delete()", self.logged())
        # the search term is what a user wrote (#1184)
        self.assertNotIn("Gobstopper", self.logged())

    def test_model_saved_logs_ids_not_content(self):
        """
        Test that the plugin data receivers log a row's ids, never its content.

        An ApiPlugin's headers may hold a credential, e.g. an Authorization header (#1184).
        """
        token = "Bearer test_receivers_token_never_logged"
        headers = [{"name": "Authorization", "value": token}]
        row = SimpleNamespace(pk=11, plugin_id=22, headers=headers, static_data={"token": token})
        saved_receivers = (
            receivers.models.handle_plugin_data_api_saved,
            receivers.models.handle_plugin_data_sql_saved,
            receivers.models.handle_plugin_data_saved,
        )
        for created in (True, False):
            for saved_receiver in saved_receivers:
                with self.subTest(receiver=saved_receiver.__name__, created=created):
                    self.capture.clear()
                    saved_receiver(sender=None, instance=row, created=created)
                    self.assertIn("id 11, plugin id 22", self.logged())
                    self.assertNotIn(token, self.logged())

    # -------------------------------------------------------------------------
    # request lifecycle signals
    # -------------------------------------------------------------------------
    def test_request_lifecycle(self):
        """Test that each request lifecycle receiver logs its signal, and logs failures as warnings."""
        plugin = self.static_plugin
        for family in ("sql", "api", "file_library", "image_search", "skill"):
            cases: dict[str, SmarterDictType] = {
                "request_started": {"function_args": {"q": "gobstoppers"}},
                "responded": {
                    "response": [{"name": "Willy"}],
                    "cached": True,
                    "sql": "SELECT 'Slugworth';",
                    "query": "Slugworth",
                    "endpoint": "/people/Slugworth/",
                },
                "failed": {"error": "it broke"},
                "request_completed": {"success": False, "duration": 0.25},
            }
            if family != "skill":
                cases["authenticated"] = {"connection": "db", "auth_method": "token", "status_code": 200}
                cases["authentication_failed"] = {"error": "HTTP 401", "status_code": 401, "provider": "brave"}
            for event, kwargs in cases.items():
                name = f"{family}_plugin_{event}"
                with self.subTest(signal=name):
                    self.capture.clear()
                    getattr(signals, name).send(sender=self.__class__, plugin=plugin, **kwargs)
                    self.assertIn(name, self.logged())
                    self.assertIn(plugin.name, self.logged())
                    if event == "request_started":
                        self.assertIn("function_args: q (11 characters)", self.logged())
                        self.assertNotIn("gobstoppers", self.logged())
                    self.assertNotIn("Willy", self.logged())
                    self.assertNotIn("Slugworth", self.logged())
                    if event in ("failed", "authentication_failed"):
                        self.assertEqual(self.capture.count(logging.WARNING), 1)
                        self.assertIn(kwargs["error"], self.logged())
                    else:
                        self.assertEqual(self.capture.count(logging.INFO), 1)
        self.capture.clear()
        signals.api_plugin_responded.send(sender=self.__class__, plugin=plugin, response="abc", cached=False)
        self.assertIn("characters: 3", self.logged())
        signals.sql_plugin_request_completed.send(sender=self.__class__, plugin=plugin, success=True, duration=1.5)
        self.assertIn("duration: 1.500s", self.logged())

    def test_sql_error_without_its_values(self):
        """Test that a database's error is logged without the value that it quotes."""
        error = "(1062, \"Duplicate entry 'jane@example.com' for key 'email'\")"
        signals.sql_plugin_failed.send(sender=self.__class__, plugin=self.static_plugin, error=error)
        self.assertIn("Duplicate entry '...'", self.logged())
        self.assertNotIn("jane", self.logged())

    def test_response_characters(self):
        """Test the length of a response, as the responded receivers log it."""
        self.assertEqual(receivers.response_characters(None), 0)
        self.assertEqual(receivers.response_characters("abcd"), 4)
        self.assertEqual(receivers.response_characters([1, 2]), len(json.dumps([1, 2])))

    def test_argument_lengths(self):
        """A log entry names a tool call's arguments, and never holds their values, e.g. a whole file."""
        content = "a" * 600_000
        described = argument_lengths({"path": "a.txt", "content": content})
        self.assertEqual(described, "path (5 characters), content (600000 characters)")
        self.assertEqual(argument_lengths({"count": 12, "tags": ["a"], "note": None}).count("characters"), 3)
        self.assertEqual(argument_lengths('{"q": 1}'), "8 characters")
        self.assertEqual(argument_lengths(None), "none")
        self.assertEqual(argument_lengths({}), "none")

    def test_skill_retrieval(self):
        """Test the SkillPlugin retrieval receivers."""
        url = "https://github.com/anthropics/skills/tree/main/skills/pdf"
        signals.skill_plugin_retrieval_started.send(sender=self.__class__, plugin=self.static_plugin, url=url)
        signals.skill_plugin_retrieved.send(
            sender=self.__class__, plugin=self.static_plugin, url=url, skill_name="pdf", resource_count=4, duration=1.0
        )
        self.assertIn("skill_name: pdf resource_count: 4", self.logged())
        signals.skill_plugin_retrieval_failed.send(
            sender=self.__class__, plugin=self.static_plugin, url=url, error="SKILL.md was not found", duration=0.1
        )
        self.assertEqual(self.capture.count(logging.WARNING), 1)
        self.assertIn("SKILL.md was not found", self.logged())

    # -------------------------------------------------------------------------
    # extension signals
    # -------------------------------------------------------------------------
    def test_extensions(self):
        """Test the extension receivers."""
        extension = SimpleNamespace(slug="weather")
        version = SimpleNamespace(version="1.1.0")
        tool = {"slug": "weather", "version": "1.1.0", "tool_name": "get_weather"}
        signals.extension_installed.send(sender=self.__class__, extension=extension, version=version)
        self.assertIn("extension_installed", self.logged())
        signals.extension_upgraded.send(
            sender=self.__class__, extension=extension, version=version, previous_version="1.0.0"
        )
        self.assertIn("previous_version: 1.0.0", self.logged())
        signals.extension_enabled.send(sender=self.__class__, extension=extension)
        signals.extension_uninstalled.send(sender=self.__class__, slug="weather")
        signals.extension_tool_called.send(sender=self.__class__, arguments={"city": "Paris"}, **tool)
        self.assertIn("arguments: city (5 characters)", self.logged())
        self.assertNotIn("Paris", self.logged())
        signals.extension_tool_responded.send(sender=self.__class__, characters=1024, **tool)
        self.assertIn("characters: 1024", self.logged())
        signals.extension_tool_completed.send(sender=self.__class__, success=True, duration=0.5, **tool)
        self.assertIn("success: True duration: 0.500s", self.logged())
        self.assertEqual(self.capture.count(logging.WARNING), 0)
        signals.extension_disabled.send(sender=self.__class__, extension=extension, reason="disabled by admin")
        signals.extension_tool_failed.send(sender=self.__class__, error="timed out", **tool)
        self.assertEqual(self.capture.count(logging.WARNING), 2)
        # the receiver runs in the thread that sent the signal, and names it.
        self.assertIn("get_weather failed in thread MainThread: timed out", self.logged())
        self.assertIn("disabled by admin", self.logged())
        self.assertIn("timed out", self.logged())
