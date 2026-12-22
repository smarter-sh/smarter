"""Tests of smarter.apps.backoffice.llmtool.extension.toolkit."""

from unittest.mock import MagicMock, patch

from waffle.models import Switch

from smarter.apps.backoffice.llmtool.end_user import EndUser, end_user_context
from smarter.apps.backoffice.llmtool.extension import toolkit as toolkit_module
from smarter.apps.backoffice.llmtool.extension.exceptions import (
    SmarterExtensionLoadError,
)
from smarter.apps.backoffice.llmtool.extension.execution import (
    EXTENSION_TOOL_CALL_KIND,
    ExtensionToolCall,
    execute_extension_call,
)
from smarter.apps.backoffice.llmtool.extension.inspection import tool_specs_for
from smarter.apps.backoffice.llmtool.extension.toolkit import ExtensionToolkit
from smarter.apps.backoffice.llmtool.runner import (
    ToolCall,
    ToolCallResult,
    executor_for,
)
from smarter.apps.backoffice.llmtool.signals import (
    extension_tool_called,
    extension_tool_completed,
    extension_tool_failed,
    extension_tool_responded,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.lib.unittest.narrowing import json_object

from .mixins import SANDBOXED, ExtensionTestMixin

ADA = EndUser(user_id="ada-1815", key="a" * 64)
GRACE = EndUser(user_id="grace-1906", key="b" * 64)


class TestExtensionToolkit(ExtensionTestMixin):
    """Test offering extension tools to the LLM, and running their calls."""

    def setUp(self):
        super().setUp()
        self.extension = self.enable_echo()
        self.toolkit = ExtensionToolkit([self.extension], account=self.account, user_profile=self.user_profile).load()

    def test_tools(self):
        """Each tool is offered as ext_<slug>_<name>, with its description and parameters."""
        names = [tool["function"]["name"] for tool in self.toolkit.tools]
        self.assertEqual(
            sorted(names),
            ["ext_echo_echo", "ext_echo_fail", "ext_echo_refuse", "ext_echo_slow", "ext_echo_unserializable"],
        )
        echo = next(tool for tool in self.toolkit.tools if tool["function"]["name"] == "ext_echo_echo")
        self.assertEqual(echo["function"]["description"], "Echo the text that it is sent, after a greeting.")
        self.assertEqual(echo["function"]["parameters"]["required"], ["text"])
        self.assertTrue(self.toolkit.is_extension_function("ext_echo_echo"))
        self.assertFalse(self.toolkit.is_extension_function("get_weather"))
        self.assertEqual(self.toolkit.extension_for("ext_echo_echo"), self.extension)
        self.assertIsNone(self.toolkit.extension_for("nope"))
        self.assertEqual(self.toolkit.tool_name_for("ext_echo_echo"), "echo")
        self.assertIsNone(self.toolkit.tool_name_for("nope"))
        self.assertEqual(self.toolkit.loaded, [self.extension])
        self.assertEqual(self.toolkit.errors, {})

    def test_toolkit_protocol(self):
        """An Extension's call names its tool, is charged to its Extension, and is cached only with a cache_ttl."""
        self.assertTrue(self.toolkit.owns("ext_echo_echo"))
        self.assertFalse(self.toolkit.owns("get_weather"))
        self.assertEqual(self.toolkit.display_name("ext_echo_echo"), "echo")
        self.assertEqual(self.toolkit.display_name("get_weather"), "get_weather")
        self.assertIsNone(self.toolkit.budget_resource("ext_echo_echo"))
        answer = self.toolkit.answer("ext_echo_echo", {"text": "protocol"})
        self.assertEqual(json_object(answer.output)["echo"], "hello protocol")
        self.assertEqual(answer.resource_locators, [self.extension.record_locator])
        record = answer.record[_InternalKeys.SMARTER_EXTENSION_KEY]
        self.assertEqual(json_object(record)["slug"], self.extension.slug)
        self.assertEqual(json_object(record)["tool"], "echo")
        self.assertIsNone(answer.plugin)
        self.assertFalse(self.toolkit.cacheable("ext_echo_echo", answer))
        with patch.object(self.toolkit.functions["ext_echo_echo"].tool, "cache_ttl", 60):
            self.assertTrue(self.toolkit.cacheable("ext_echo_echo", answer))
        unknown = self.toolkit.answer("get_weather", {})
        self.assertEqual(unknown.resource_locators, [])
        self.assertEqual(unknown.record, {})

    def test_call(self):
        """A call validates its arguments, runs with the extension's settings and context, and sends signals."""
        received = []
        for signal in (extension_tool_called, extension_tool_responded):
            signal.connect(
                lambda **kwargs: received.append(kwargs["signal"]), weak=False, dispatch_uid=f"t{id(signal)}"
            )
        try:
            result = self.toolkit.call("ext_echo_echo", '{"text": "world"}')
        finally:
            for signal in (extension_tool_called, extension_tool_responded):
                signal.disconnect(dispatch_uid=f"t{id(signal)}")
        self.assertEqual(result, {"echo": "hello world", "has_api_key": True, "account": self.account.account_number})
        self.assertEqual(received, [extension_tool_called, extension_tool_responded])
        result = json_object(self.toolkit.call("ext_echo_echo", {"text": "dict"}))
        self.assertEqual(result["echo"], "hello dict")

    def test_tools_are_not_cached_by_default(self):
        """A tool without cache_ttl runs on every call, because its result may depend on who calls it."""
        self.assertEqual(self.toolkit.functions["ext_echo_echo"].tool.cache_ttl, 0)
        with patch.object(ExtensionToolkit, "execute", autospec=True, side_effect=ExtensionToolkit.execute) as execute:
            self.toolkit.call("ext_echo_echo", {"text": "twice"})
            self.toolkit.call("ext_echo_echo", {"text": "twice"})
        self.assertEqual(execute.call_count, 2)

    def test_cache_ttl_caches_results(self):
        """A tool that sets cache_ttl runs once per arguments, and its cached results are reported as cached."""
        responded = []
        extension_tool_responded.connect(
            lambda **kwargs: responded.append(kwargs["cached"]), weak=False, dispatch_uid="cached"
        )
        try:
            with (
                patch.object(self.toolkit.functions["ext_echo_echo"].tool, "cache_ttl", 60),
                patch.object(
                    ExtensionToolkit, "execute", autospec=True, side_effect=ExtensionToolkit.execute
                ) as execute,
            ):
                first = self.toolkit.call("ext_echo_echo", {"text": "cached"})
                second = self.toolkit.call("ext_echo_echo", '{"text": "cached"}')
                other = self.toolkit.call("ext_echo_echo", {"text": "other"})
        finally:
            extension_tool_responded.disconnect(dispatch_uid="cached")
        self.assertEqual(first, second)
        self.assertEqual(json_object(other)["echo"], "hello other")
        self.assertEqual(execute.call_count, 2)
        self.assertEqual(responded, [False, True, False])

    def test_cache_ttl_never_caches_errors(self):
        """A tool that fails is run again on the next call, even when it sets cache_ttl."""
        with (
            patch.object(self.toolkit.functions["ext_echo_fail"].tool, "cache_ttl", 60),
            patch.object(ExtensionToolkit, "execute", autospec=True, side_effect=ExtensionToolkit.execute) as execute,
        ):
            self.assertIn("error", json_object(self.toolkit.call("ext_echo_fail", None)))
            self.assertIn("error", json_object(self.toolkit.call("ext_echo_fail", None)))
        self.assertEqual(execute.call_count, 2)

    def test_a_tool_learns_who_the_signed_in_user_is(self):
        """A tool reads the id of the chat's signed-in user from its context, and nothing in an anonymous session."""
        with end_user_context(ADA):
            result = json_object(self.toolkit.call("ext_echo_echo", {"text": "who am I"}))
        self.assertEqual(result["end_user_id"], ADA.user_id)
        result = json_object(self.toolkit.call("ext_echo_echo", {"text": "who am I"}))
        self.assertNotIn("end_user_id", result)

    def test_users_never_share_cached_results(self):
        """Two users who ask the same question each get their own answer, also from the cache."""
        with (
            patch.object(self.toolkit.functions["ext_echo_echo"].tool, "cache_ttl", 60),
            patch.object(ExtensionToolkit, "execute", autospec=True, side_effect=ExtensionToolkit.execute) as execute,
        ):
            for user in (ADA, GRACE, ADA, GRACE):
                with end_user_context(user):
                    result = json_object(self.toolkit.call("ext_echo_echo", {"text": "my grades"}))
                self.assertEqual(result["end_user_id"], user.user_id)
            result = json_object(self.toolkit.call("ext_echo_echo", {"text": "my grades"}))
            self.assertNotIn("end_user_id", result)
        self.assertEqual(execute.call_count, 3)

    def test_a_tool_that_requires_a_user_is_not_offered_to_anonymous_visitors(self):
        """A tool with requires_end_user is offered only in an authenticated session."""
        specs = [
            spec.model_copy(update={"requires_end_user": spec.name == "echo"})
            for spec in tool_specs_for(self.extension.installed_version)  # type: ignore[arg-type]
        ]
        with patch.object(toolkit_module, "tool_specs_for", return_value=specs):
            anonymous = ExtensionToolkit([self.extension], account=self.account).load()
            with end_user_context(ADA):
                authenticated = ExtensionToolkit([self.extension], account=self.account).load()
        self.assertFalse(anonymous.is_extension_function("ext_echo_echo"))
        self.assertTrue(anonymous.is_extension_function("ext_echo_fail"))
        self.assertEqual(anonymous.signed_in_only, ["echo"])
        self.assertTrue(authenticated.is_extension_function("ext_echo_echo"))
        self.assertEqual(authenticated.signed_in_only, [])

    def test_the_users_id_is_not_logged(self):
        """The id is left out of the call's representation, and of the error that the receivers log."""
        runner = MagicMock()
        runner.run.return_value = ToolCallResult(failure=f"no student {ADA.user_id}")
        errors = []
        extension_tool_failed.connect(lambda **kwargs: errors.append(kwargs["error"]), weak=False, dispatch_uid="id")
        self.addCleanup(extension_tool_failed.disconnect, dispatch_uid="id")
        with patch.object(toolkit_module, "get_tool_runner", return_value=runner), end_user_context(ADA):
            self.toolkit.call("ext_echo_echo", {"text": "x"})
        call = runner.run.call_args.args[0]
        self.assertEqual(call.end_user_id, ADA.user_id)
        self.assertNotIn(ADA.user_id, repr(call))
        self.assertEqual(errors, ["no student {smarter_user_id}"])

    def test_call_with_switch(self):
        """A tool reads the extension's own switches."""
        Switch.objects.filter(name="ext_echo_verbose").update(active=True)
        result = json_object(self.toolkit.call("ext_echo_echo", {"text": "x"}))
        self.assertEqual(result["version"], "1.0.0")

    def test_errors_are_returned_to_the_llm(self):
        """Invalid arguments, exceptions, refusals, timeouts and non-JSON results are returned as errors."""
        failures = []
        extension_tool_failed.connect(lambda **kwargs: failures.append(kwargs["error"]), weak=False, dispatch_uid="tf")
        try:
            cases = {
                ("ext_echo_echo", "{not json"): "not valid JSON",
                ("ext_echo_echo", "{}"): "Invalid arguments: text",
                ("ext_echo_echo", '{"text": ""}'): "Invalid arguments",
                ("ext_echo_echo", "[]"): "Invalid arguments: text",
                ("ext_echo_fail", None): "RuntimeError: this tool always fails",
                ("ext_echo_refuse", ""): "I refuse",
                ("ext_echo_slow", None): "did not finish within 2 seconds",
                ("ext_echo_unserializable", None): "not JSON",
                ("nope", None): "not an extension tool",
            }
            for (function_name, arguments), message in cases.items():
                with self.subTest(function_name=function_name, arguments=arguments):
                    result = json_object(self.toolkit.call(function_name, arguments))
                    self.assertIn(message, result["error"])
        finally:
            extension_tool_failed.disconnect(dispatch_uid="tf")
        self.assertEqual(len(failures), 8)

    # =========================================================================
    # the tool runner
    # =========================================================================
    def test_call_goes_through_the_tool_runner(self):
        """A call reaches the runner resolved: its arguments, decrypted settings, switches and caller, as plain values."""
        runner = MagicMock()
        runner.run.return_value = ToolCallResult(value={"echo": "stub"})
        with patch("smarter.apps.backoffice.llmtool.extension.toolkit.get_tool_runner", return_value=runner):
            result = self.toolkit.call("ext_echo_echo", {"text": "world"})
        self.assertEqual(result, {"echo": "stub"})
        call = runner.run.call_args.args[0]
        self.assertIsInstance(call, ExtensionToolCall)
        self.assertEqual((call.slug, call.version, call.tool_name), ("echo", "1.0.0", "echo"))
        self.assertEqual(call.sha256, self.extension.installed_version.sha256)  # type: ignore[union-attr]
        self.assertEqual(call.arguments, {"text": "world"})
        self.assertEqual(call.settings["api_key"], "a-test-value")
        self.assertEqual(call.switches, {"verbose": False})
        self.assertEqual(call.account_number, self.account.account_number)
        self.assertEqual(call.user_id, self.user_profile.user_id)  # type: ignore[union-attr]
        self.assertNotIn("a-test-value", repr(call))
        self.assertEqual(ExtensionToolCall.model_validate_json(call.model_dump_json()), call)

    def test_runner_failure_is_an_error_for_the_llm(self):
        """A runner's failure reaches the LLM as an error, sends extension_tool_failed, and is never cached."""
        runner = MagicMock()
        runner.run.return_value = ToolCallResult(failure="The tool failed: boom")
        with (
            patch("smarter.apps.backoffice.llmtool.extension.toolkit.get_tool_runner", return_value=runner),
            patch.object(self.toolkit.functions["ext_echo_echo"].tool, "cache_ttl", 60),
        ):
            self.assertEqual(self.toolkit.call("ext_echo_echo", {"text": "x"}), {"error": "The tool failed: boom"})
            self.toolkit.call("ext_echo_echo", {"text": "x"})
        self.assertEqual(runner.run.call_count, 2)

    def test_extension_kind_is_registered(self):
        """The tool runner finds the extension executor."""
        self.assertIs(executor_for(EXTENSION_TOOL_CALL_KIND), execute_extension_call)

    def test_executor_refuses_what_it_cannot_run(self):
        """The executor fails a call to an unknown archive or tool, or with invalid arguments, and refuses another kind."""
        sha256 = self.extension.installed_version.sha256  # type: ignore[union-attr]
        cases = {
            "no installed version": ExtensionToolCall(slug="echo", version="9", sha256="0" * 64, tool_name="echo"),
            "has no tool": ExtensionToolCall(slug="echo", version="1.0.0", sha256=sha256, tool_name="nope"),
            "Invalid arguments": ExtensionToolCall(slug="echo", version="1.0.0", sha256=sha256, tool_name="echo"),
        }
        for message, call in cases.items():
            with self.subTest(message=message):
                self.assertIn(message, execute_extension_call(call).failure or "")
        with self.assertRaises(TypeError):
            execute_extension_call(ToolCall(kind="other"))

    def test_completed_is_sent_last(self):
        """Every call to an extension tool ends with extension_tool_completed, which says whether it succeeded."""
        received = []
        for signal in (
            extension_tool_called,
            extension_tool_responded,
            extension_tool_failed,
            extension_tool_completed,
        ):
            signal.connect(
                lambda signal, **kwargs: received.append((signal, kwargs)), weak=False, dispatch_uid=f"c{id(signal)}"
            )
        try:
            self.toolkit.call("ext_echo_echo", {"text": "world"})
            succeeded = list(received)
            received.clear()
            self.toolkit.call("ext_echo_fail", None)
            failed = list(received)
            received.clear()
            self.toolkit.call("ext_echo_echo", "{not json")
            invalid = list(received)
            received.clear()
            self.toolkit.call("nope", None)
        finally:
            for signal in (
                extension_tool_called,
                extension_tool_responded,
                extension_tool_failed,
                extension_tool_completed,
            ):
                signal.disconnect(dispatch_uid=f"c{id(signal)}")
        self.assertEqual(
            [signal for signal, _ in succeeded],
            [extension_tool_called, extension_tool_responded, extension_tool_completed],
        )
        completed = succeeded[-1][1]
        self.assertEqual((completed["slug"], completed["tool_name"]), ("echo", "echo"))
        self.assertTrue(completed["success"])
        self.assertGreaterEqual(completed["duration"], 0.0)
        self.assertEqual(
            [signal for signal, _ in failed], [extension_tool_called, extension_tool_failed, extension_tool_completed]
        )
        self.assertFalse(failed[-1][1]["success"])
        self.assertEqual([signal for signal, _ in invalid], [extension_tool_failed, extension_tool_completed])
        self.assertFalse(invalid[-1][1]["success"])
        # a function that is not one of the toolkit's tools has no extension to report.
        self.assertEqual(received, [])

    def test_skipped_extensions(self):
        """Disabled, unavailable and broken extensions are skipped and reported."""
        self.installer.disable(self.extension)
        toolkit = ExtensionToolkit([self.extension]).load()
        self.assertEqual(toolkit.errors, {"echo": "the extension is disabled"})
        self.assertEqual(toolkit.tools, [])

        self.installer.enable(self.extension)
        self.extension.all_accounts = False
        self.extension.save()
        self.assertFalse(self.extension.is_available_to(None))
        toolkit = ExtensionToolkit([self.extension], account=self.account).load()
        self.assertEqual(toolkit.errors, {"echo": "the extension is not available to this account"})
        self.extension.accounts.add(self.account)
        self.assertEqual(len(ExtensionToolkit([self.extension], account=self.account).load().tools), 5)

        with patch.object(toolkit_module, "tool_specs_for", side_effect=SmarterExtensionLoadError("cannot import")):
            toolkit = ExtensionToolkit([self.extension], account=self.account).load()
        self.assertEqual(toolkit.errors, {"echo": "cannot import"})

    def test_skipped_without_a_sandbox(self):
        """Without the Extension worker, only an Official extension's tools are offered."""
        with patch(SANDBOXED, return_value=False):
            toolkit = ExtensionToolkit([self.extension], account=self.account).load()
            self.assertEqual(toolkit.tools, [])
            self.assertIn("no sandbox", toolkit.errors["echo"])
            self.extension.trust_badge = "official"
            toolkit = ExtensionToolkit([self.extension], account=self.account).load()
        self.assertEqual(len(toolkit.tools), 5)

    def test_function_name(self):
        """Function names are at most 64 characters, and unique."""
        name = self.toolkit.function_name("a-very-long-extension-slug-that-is-long", "and_a_very_long_tool_name_too")
        self.assertLessEqual(len(name), 64)
        self.assertTrue(name.startswith("ext_a_very_long"))
        self.assertNotEqual(self.toolkit.function_name("echo", "echo"), "ext_echo_echo")
