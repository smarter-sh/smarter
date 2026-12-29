"""
Test :mod:`smarter.apps.backoffice.mcpclient.toolkit`.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from typing import Optional
from unittest import mock

from smarter.apps.backoffice.llmtool.end_user import EndUser, end_user_context
from smarter.apps.backoffice.llmtool.plugin.tests.base_classes import capture_signal
from smarter.apps.backoffice.llmtool.runner import ToolCallResult
from smarter.apps.backoffice.mcpclient.connection import (
    MCPServerConnection,
    MCPToolInfo,
    MCPToolResult,
)
from smarter.apps.backoffice.mcpclient.exceptions import SmarterMCPClientConnectionError
from smarter.apps.backoffice.mcpclient.execution import TOOL, MCPToolCall
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.signals import (
    mcpclient_resource_read,
    mcpclient_tool_called,
    mcpclient_tool_failed,
    mcpclient_tool_responded,
)
from smarter.apps.backoffice.mcpclient.toolkit import (
    MAX_DESCRIPTION_LENGTH,
    MAX_FUNCTION_NAME_LENGTH,
    MCPToolkit,
    input_schema,
    needs_approval,
    needs_confirmation,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.lib.typing import required

from .base_classes import (
    README_TEXT,
    README_URI,
    TEST_SERVER_INSTRUCTIONS,
    MCPClientTestBase,
    mock_mcp_server,
)

ADA = EndUser(user_id="ada-1815", key="a" * 64)
GRACE = EndUser(user_id="grace-1906", key="b" * 64)

RUNNER_PATCH = "smarter.apps.backoffice.mcpclient.execution.get_tool_runner"


class TestMCPToolkit(MCPClientTestBase):
    """Test MCPToolkit."""

    def load(self, *mcpclients) -> MCPToolkit:
        """Return a toolkit loaded from the test server."""
        with mock_mcp_server():
            return MCPToolkit(list(mcpclients) or [self.mcpclient]).load()

    def function_name(self, toolkit: MCPToolkit, tool_name: str) -> str:
        """Return the function name of one of the test MCPClient's tools."""
        return next(
            name
            for name, function in toolkit.functions.items()
            if function.mcpclient.pk == self.mcpclient.pk and function.tool_name == tool_name
        )

    def test_tools(self):
        """Test that the allowed tools become OpenAI function tools."""
        toolkit = self.load()
        tool_names = sorted(function.tool_name for function in toolkit.functions.values() if function.tool_name)
        self.assertEqual(tool_names, ["add_numbers", "echo", "fail"])
        echo = next(tool for tool in toolkit.tools if tool["function"]["name"] == f"mcp{self.mcpclient.id}_echo")
        self.assertEqual(echo["type"], "function")
        self.assertIn("Repeat the text.", echo["function"]["description"])
        self.assertIn(self.mcpclient.name, echo["function"]["description"])
        self.assertEqual(echo["function"]["parameters"]["type"], "object")
        self.assertIn("text", echo["function"]["parameters"]["properties"])
        self.assertEqual(toolkit.connected, [self.mcpclient])
        self.assertEqual(toolkit.errors, {})

    def test_read_resource_tool(self):
        """Test that a read_resource tool is added when the MCPClient allows resources."""
        toolkit = self.load()
        name = f"mcp{self.mcpclient.id}_read_resource"
        self.assertTrue(toolkit.owns(name))
        tool = next(tool for tool in toolkit.tools if tool["function"]["name"] == name)
        self.assertIn("docs://test/*", tool["function"]["description"])
        self.assertEqual(tool["function"]["parameters"]["required"], ["uri"])

    def test_no_read_resource_tool(self):
        """Test that no read_resource tool is added when the MCPClient allows no resources."""
        mcpclient = self.new_mcpclient("test_mcpclient_no_resources", allowed_resources=[])
        toolkit = self.load(mcpclient)
        self.assertFalse(any(function.kind == "read_resource" for function in toolkit.functions.values()))

    def test_instructions(self):
        """Test that the servers' instructions are returned for the system prompt."""
        toolkit = self.load()
        system_prompt = required(toolkit.system_prompt(), "system_prompt")
        self.assertIn(TEST_SERVER_INSTRUCTIONS, system_prompt)
        self.assertIn(self.mcpclient.name, system_prompt)

    def test_no_instructions(self):
        """Test that includeInstructions false omits the server's instructions."""
        mcpclient = self.new_mcpclient("test_mcpclient_no_instructions", include_instructions=False)
        self.assertIsNone(self.load(mcpclient).system_prompt())

    def test_call(self):
        """Test that a tool call runs on the MCP server, and sends signals."""
        toolkit = self.load()
        with (
            mock_mcp_server(),
            capture_signal(mcpclient_tool_called) as called,
            capture_signal(mcpclient_tool_responded) as responded,
        ):
            result = toolkit.call(self.function_name(toolkit, "add_numbers"), {"a": 40, "b": 2})
        self.assertEqual(result, "42")
        self.assertEqual(called[0]["tool_name"], "add_numbers")
        self.assertEqual(called[0]["arguments"], {"a": 40, "b": 2})
        self.assertFalse(responded[0]["is_error"])
        self.assertEqual(responded[0]["characters"], 2)

    def test_call_tool_error(self):
        """Test that a tool's error is returned to the LLM as text."""
        toolkit = self.load()
        with mock_mcp_server():
            result = toolkit.call(self.function_name(toolkit, "fail"), {})
        self.assertTrue(result.startswith("Error:"))

    def test_call_read_resource(self):
        """Test that the read_resource tool reads an allowed resource, and refuses others."""
        toolkit = self.load()
        name = f"mcp{self.mcpclient.id}_read_resource"
        with mock_mcp_server(), capture_signal(mcpclient_resource_read) as read:
            self.assertEqual(toolkit.call(name, {"uri": README_URI}), README_TEXT)
            refused = toolkit.call(name, {"uri": "file:///etc/passwd"})
        self.assertEqual(read[0]["uri"], README_URI)
        self.assertTrue(refused.startswith("Error:"))
        self.assertIn("does not allow", refused)

    def test_call_unreachable(self):
        """Test that an unreachable server is reported to the LLM as text, and sends mcpclient_tool_failed."""
        toolkit = self.load()
        with (
            mock.patch.object(
                MCPServerConnection, "call_tool", side_effect=SmarterMCPClientConnectionError("server is down")
            ),
            capture_signal(mcpclient_tool_failed) as failed,
        ):
            result = toolkit.call(self.function_name(toolkit, "echo"), {"text": "hi"})
        self.assertIn("server is down", result)
        self.assertEqual(failed[0]["tool_name"], "echo")

    # =========================================================================
    # the tool runner
    # =========================================================================
    def fake_runner(self, result: ToolCallResult) -> mock.MagicMock:
        """Return a stand-in for the tool runner, which answers every call with a result."""
        runner = mock.MagicMock()
        runner.run.return_value = result
        return runner

    def test_call_goes_through_the_tool_runner(self):
        """Test that a tool call is resolved in the app, into an MCPToolCall, and run by the tool runner."""
        toolkit = self.load()
        runner = self.fake_runner(ToolCallResult(value="42"))
        with mock.patch(RUNNER_PATCH, return_value=runner):
            result = toolkit.call(self.function_name(toolkit, "add_numbers"), {"a": 40, "b": 2})
        self.assertEqual(result, "42")
        call = runner.run.call_args.args[0]
        self.assertIsInstance(call, MCPToolCall)
        self.assertEqual(call.operation, TOOL)
        self.assertEqual(call.tool_name, "add_numbers")
        self.assertEqual(call.arguments, {"a": 40, "b": 2})
        self.assertEqual(call.endpoint.endpoint_url, self.mcpclient.endpoint_url)
        self.assertEqual(call.endpoint.headers["X-Client-Id"], "smarter-tests")

    def test_runner_failure_and_tool_error(self):
        """Test that a runner's failure and a tool's error both reach the LLM as text, and neither is cached."""
        toolkit = self.load()
        name = self.function_name(toolkit, "echo")
        failure = self.fake_runner(ToolCallResult(failure="server is down"))
        with mock.patch(RUNNER_PATCH, return_value=failure), capture_signal(mcpclient_tool_failed) as failed:
            self.assertEqual(toolkit.call(name, {"text": "x"}), "Error: server is down")
        self.assertEqual(failed[0]["tool_name"], "echo")
        tool_error = self.fake_runner(ToolCallResult(value="bad text", is_error=True))
        with mock.patch(RUNNER_PATCH, return_value=tool_error):
            self.assertEqual(toolkit.call(name, {"text": "x"}), "Error: bad text")
        # neither was cached: the next call runs again.
        succeeded = self.fake_runner(ToolCallResult(value="x"))
        with mock.patch(RUNNER_PATCH, return_value=succeeded):
            self.assertEqual(toolkit.call(name, {"text": "x"}), "x")
        succeeded.run.assert_called_once()

    def test_failed_resource_read_reports_no_uri(self):
        """Test that the signal of a failed resource read, which is logged, doesn't name the resource."""
        toolkit = self.load()
        # a URI that no other test reads, so that no cached result answers the call.
        uri = "docs://test/refused"
        name = f"mcp{self.mcpclient.id}_read_resource"
        failure = self.fake_runner(ToolCallResult(failure=f"Unknown resource: {uri}"))
        with mock.patch(RUNNER_PATCH, return_value=failure), capture_signal(mcpclient_tool_failed) as failed:
            result = toolkit.call(name, {"uri": uri})
        self.assertIn(uri, result)
        self.assertEqual(failed[0]["error"], "Unknown resource: <uri>")

    def test_refused_resource_is_never_resolved(self):
        """Test that a resource URI that the MCPClient doesn't allow is refused before its credential is read."""
        toolkit = self.load()
        name = f"mcp{self.mcpclient.id}_read_resource"
        runner = self.fake_runner(ToolCallResult(value="secret"))
        with (
            mock.patch(RUNNER_PATCH, return_value=runner),
            mock.patch.object(MCPServerConnection, "endpoint") as endpoint,
        ):
            refused = toolkit.call(name, {"uri": "file:///etc/passwd"})
        self.assertIn("does not allow", refused)
        endpoint.assert_not_called()
        runner.run.assert_not_called()

    def test_toolkit_protocol(self):
        """An MCP call names its tool, is budgeted and charged to its MCPClient, and is cached only if it only reads."""
        toolkit = self.load()
        add_numbers = self.function_name(toolkit, "add_numbers")
        echo = self.function_name(toolkit, "echo")
        self.assertTrue(toolkit.owns(add_numbers))
        self.assertFalse(toolkit.owns("get_weather"))
        self.assertEqual(toolkit.display_name(add_numbers), "add_numbers")
        # a resource read has no tool's name, so it keeps its function's.
        read_resource = f"mcp{self.mcpclient.id}_read_resource"
        self.assertEqual(toolkit.display_name(read_resource), read_resource)
        self.assertEqual(toolkit.display_name("get_weather"), "get_weather")
        self.assertEqual(toolkit.budget_resource(add_numbers), self.mcpclient.record_locator)
        self.assertIsNone(toolkit.budget_resource("get_weather"))
        with mock_mcp_server():
            answer = toolkit.answer(add_numbers, {"a": 40, "b": 2})
        self.assertEqual(answer.output, "42")
        self.assertEqual(answer.resource_locators, [self.mcpclient.record_locator])
        self.assertEqual(
            answer.record[_InternalKeys.SMARTER_MCPCLIENT_KEY],
            {"id": self.mcpclient.id, "name": self.mcpclient.name, "tool": "add_numbers"},
        )
        self.assertFalse(toolkit.cacheable(add_numbers, answer))
        self.assertEqual(toolkit.cacheable(echo, answer), bool(self.mcpclient.cache_ttl))
        unknown = toolkit.answer("get_weather", {})
        self.assertEqual(unknown.resource_locators, [])

    def test_read_only(self):
        """Test that a tool is read-only when the server marks it readOnlyHint, and the read_resource tool always is."""
        toolkit = self.load()
        self.assertTrue(toolkit.functions[self.function_name(toolkit, "echo")].read_only)
        self.assertFalse(toolkit.functions[self.function_name(toolkit, "add_numbers")].read_only)
        self.assertTrue(toolkit.functions[f"mcp{self.mcpclient.id}_read_resource"].read_only)
        self.assertTrue(toolkit.functions[self.function_name(toolkit, "echo")].cacheable)
        self.assertFalse(toolkit.functions[self.function_name(toolkit, "add_numbers")].cacheable)
        self.assertTrue(toolkit.functions[f"mcp{self.mcpclient.id}_read_resource"].cacheable)

    def test_staff_endpoint_tools_are_never_cached(self):
        """The platform's staff-only MCPServer endpoint answers for the user who is chatting, and audits every call: never cached."""
        with mock.patch("smarter.apps.backoffice.mcpclient.toolkit.is_staff_endpoint_url", return_value=True):
            toolkit = self.load()
        name = self.function_name(toolkit, "echo")
        self.assertTrue(toolkit.functions[name].read_only)
        self.assertFalse(toolkit.functions[name].cacheable)
        self.assertFalse(toolkit.functions[f"mcp{self.mcpclient.id}_read_resource"].cacheable)
        with (
            mock_mcp_server(),
            mock.patch.object(
                MCPServerConnection, "call_tool", autospec=True, side_effect=MCPServerConnection.call_tool
            ) as call_tool,
        ):
            toolkit.call(name, {"text": "every time"})
            toolkit.call(name, {"text": "every time"})
        self.assertEqual(call_tool.call_count, 2)

    def test_read_only_tool_is_cached(self):
        """Test that a read-only tool's result is cached, by its arguments, and reported as cached."""
        toolkit = self.load()
        name = self.function_name(toolkit, "echo")
        with (
            mock_mcp_server(),
            mock.patch.object(
                MCPServerConnection, "call_tool", autospec=True, side_effect=MCPServerConnection.call_tool
            ) as call_tool,
            capture_signal(mcpclient_tool_called) as called,
            capture_signal(mcpclient_tool_responded) as responded,
        ):
            first = toolkit.call(name, {"text": "cached once"})
            second = toolkit.call(name, {"text": "cached once"})
            other = toolkit.call(name, {"text": "other arguments"})
        self.assertEqual((first, second, other), ("cached once", "cached once", "other arguments"))
        self.assertEqual(call_tool.call_count, 2)
        self.assertEqual(len(called), 3)
        self.assertEqual([signal["cached"] for signal in responded], [False, True, False])

    def test_users_never_share_cached_results(self):
        """A server that learns who the user is has its results cached for each user, and any other server's are shared."""
        for send_user_id, expected_calls in ((True, 2), (False, 1)):
            with self.subTest(send_user_id=send_user_id):
                mcpclient = self.new_mcpclient(f"test_mcpclient_users_{send_user_id}", send_user_id=send_user_id)
                with end_user_context(ADA):
                    toolkit = self.load(mcpclient)
                connections: list[Optional[str]] = []

                def run(call, sent_to=connections):
                    """Answer with the id that the server was sent."""
                    sent_to.append(call.endpoint.headers.get("X-Smarter-User-ID"))
                    return ToolCallResult(value=f"grades of {sent_to[-1]}")

                runner = mock.MagicMock()
                runner.run.side_effect = run
                answers = []
                with mock.patch(RUNNER_PATCH, return_value=runner):
                    for user in (ADA, GRACE, ADA, GRACE):
                        with end_user_context(user):
                            answers.append(toolkit.call(f"mcp{mcpclient.id}_echo", {"text": "my grades"}))
                self.assertEqual(len(connections), expected_calls)
                if send_user_id:
                    self.assertEqual(answers, ["grades of ada-1815", "grades of grace-1906"] * 2)
                else:
                    self.assertEqual(answers, ["grades of None"] * 4)

    def test_a_server_that_learns_the_user_is_not_offered_to_anonymous_visitors(self):
        """With sendUserId, an anonymous session has none of the server's tools, and doesn't contact it."""
        mcpclient = self.new_mcpclient("test_mcpclient_signed_in", send_user_id=True)
        with mock.patch("smarter.apps.backoffice.mcpclient.toolkit.get_cached_catalog") as get_cached_catalog:
            toolkit = MCPToolkit([mcpclient]).load()
        get_cached_catalog.assert_not_called()
        self.assertEqual(toolkit.tools, [])
        self.assertEqual(toolkit.errors, {})
        self.assertEqual(toolkit.signed_in_only, [mcpclient.name])

    def test_tool_that_is_not_read_only_is_not_cached(self):
        """Test that a tool that may change something is called every time."""
        toolkit = self.load()
        name = self.function_name(toolkit, "add_numbers")
        with (
            mock_mcp_server(),
            mock.patch.object(
                MCPServerConnection, "call_tool", autospec=True, side_effect=MCPServerConnection.call_tool
            ) as call_tool,
        ):
            self.assertEqual(toolkit.call(name, {"a": 1, "b": 2}), "3")
            self.assertEqual(toolkit.call(name, {"a": 1, "b": 2}), "3")
        self.assertEqual(call_tool.call_count, 2)

    def test_read_only_tool_error_is_not_cached(self):
        """Test that an error reported by a read-only tool is returned to the LLM, and not cached."""
        toolkit = self.load()
        name = self.function_name(toolkit, "echo")
        with (
            mock.patch.object(
                MCPServerConnection, "call_tool", return_value=MCPToolResult(text="no such text", is_error=True)
            ) as call_tool,
            capture_signal(mcpclient_tool_responded) as responded,
        ):
            first = toolkit.call(name, {"text": "an error"})
            second = toolkit.call(name, {"text": "an error"})
        self.assertEqual(first, "Error: no such text")
        self.assertEqual(second, first)
        self.assertEqual(call_tool.call_count, 2)
        self.assertTrue(all(signal["is_error"] and not signal["cached"] for signal in responded))

    def test_cache_ttl_zero_disables_the_cache(self):
        """Test that an MCPClient with cacheTtl 0 calls even its read-only tools every time."""
        mcpclient = self.new_mcpclient("test_mcpclient_no_cache", cache_ttl=0)
        toolkit = self.load(mcpclient)
        name = next(name for name, function in toolkit.functions.items() if function.tool_name == "echo")
        with (
            mock_mcp_server(),
            mock.patch.object(
                MCPServerConnection, "call_tool", autospec=True, side_effect=MCPServerConnection.call_tool
            ) as call_tool,
        ):
            toolkit.call(name, {"text": "uncached"})
            toolkit.call(name, {"text": "uncached"})
        self.assertEqual(call_tool.call_count, 2)

    def test_read_resource_is_cached(self):
        """Test that a resource read is cached, and reported as cached."""
        toolkit = self.load()
        name = f"mcp{self.mcpclient.id}_read_resource"
        with (
            mock_mcp_server(),
            mock.patch.object(
                MCPServerConnection, "read_resource", autospec=True, side_effect=MCPServerConnection.read_resource
            ) as read_resource,
            capture_signal(mcpclient_resource_read) as read,
        ):
            self.assertEqual(toolkit.call(name, {"uri": README_URI, "x": 1}), README_TEXT)
            self.assertEqual(toolkit.call(name, {"x": 1, "uri": README_URI}), README_TEXT)
        self.assertEqual(read_resource.call_count, 1)
        self.assertEqual([signal["cached"] for signal in read], [False, True])

    def test_call_unknown_function(self):
        """Test that an unknown function name is reported to the LLM as text."""
        self.assertTrue(self.load().call("mcp0_nothing", {}).startswith("Error:"))

    def test_unreachable_server_is_skipped(self):
        """Test that an MCPClient whose server cannot be reached is skipped, and reported."""
        down = self.new_mcpclient("test_mcpclient_down", endpoint_url="https://down.example.com/mcp")

        real_discover = MCPServerConnection.discover

        def discover(connection):
            # the executor's connection is built from the resolved endpoint, which names the MCPClient.
            if connection.name == down.name:
                raise SmarterMCPClientConnectionError("server is down")
            return real_discover(connection)

        with mock_mcp_server(), mock.patch.object(MCPServerConnection, "discover", discover):
            toolkit = MCPToolkit([down, self.mcpclient]).load()
        self.assertEqual(toolkit.connected, [self.mcpclient])
        self.assertIn("server is down", toolkit.errors[down.name])
        self.assertTrue(toolkit.tools)
        self.assertFalse(any(function.mcpclient.pk == down.pk for function in toolkit.functions.values()))

    def test_function_names(self):
        """Test that function names are sanitized, limited to 64 characters, and unique."""
        toolkit = MCPToolkit([self.mcpclient])
        name = toolkit.function_name(self.mcpclient, "resolve-library-id")
        self.assertEqual(name, f"mcp{self.mcpclient.id}_resolve-library-id")
        self.assertEqual(toolkit.function_name(self.mcpclient, "a.b/c d"), f"mcp{self.mcpclient.id}_a_b_c_d")
        long_name = toolkit.function_name(self.mcpclient, "x" * 100)
        self.assertEqual(len(long_name), MAX_FUNCTION_NAME_LENGTH)
        # two tools whose sanitized names collide get distinct function names
        toolkit.functions[toolkit.function_name(self.mcpclient, "a.b")] = mock.MagicMock()
        self.assertNotEqual(toolkit.function_name(self.mcpclient, "a_b"), f"mcp{self.mcpclient.id}_a_b")

    def test_long_description(self):
        """Test that a long tool description is truncated."""
        toolkit = MCPToolkit([self.mcpclient])
        tool = MCPToolInfo(name="long", description="x" * 5000)
        with mock.patch("smarter.apps.backoffice.mcpclient.toolkit.get_cached_catalog") as catalog:
            catalog.return_value.tools = [tool]
            catalog.return_value.has_resources = False
            catalog.return_value.instructions = None
            toolkit.mcpclients = [self.new_mcpclient("test_mcpclient_long", allowed_tools=[])]
            toolkit.load()
        self.assertEqual(len(toolkit.tools[0]["function"]["description"]), MAX_DESCRIPTION_LENGTH)

    def test_input_schema(self):
        """Test that a tool's input schema becomes an object schema, without $schema."""
        schema = input_schema(MCPToolInfo(name="t", input_schema={"$schema": "x", "properties": {"a": {}}}))
        self.assertEqual(schema, {"type": "object", "properties": {"a": {}}})
        self.assertEqual(input_schema(MCPToolInfo(name="t")), {"type": "object", "properties": {}})

    def test_confirm(self):
        """Test that, by default, a tool that the server doesn't mark read-only waits for the user's confirmation."""
        toolkit = self.load()
        self.assertFalse(toolkit.functions[self.function_name(toolkit, "echo")].confirm)
        self.assertTrue(toolkit.functions[self.function_name(toolkit, "add_numbers")].confirm)
        self.assertFalse(toolkit.functions[f"mcp{self.mcpclient.id}_read_resource"].confirm)


class TestNeedsConfirmation(MCPClientTestBase):
    """Test needs_confirmation(), which says which MCP tools wait for the user to allow each call."""

    def test_patterns(self):
        """Test that a tool that a requireConfirmation pattern names waits, even when the server marks it read-only."""
        mcpclient = MCPClient(require_confirmation=["delete_*"], confirm_destructive=False)
        read_only = MCPToolInfo(name="delete_row", read_only=True)
        self.assertTrue(needs_confirmation(mcpclient, read_only))
        self.assertFalse(needs_confirmation(mcpclient, MCPToolInfo(name="list_rows")))

    def test_confirm_destructive(self):
        """Test that confirmDestructive adds the tools that aren't marked read-only, or are marked destructive."""
        mcpclient = MCPClient(require_confirmation=[], confirm_destructive=True)
        self.assertTrue(needs_confirmation(mcpclient, MCPToolInfo(name="unmarked")))
        self.assertFalse(needs_confirmation(mcpclient, MCPToolInfo(name="reader", read_only=True)))
        both = MCPToolInfo(name="both", read_only=True, destructive=True)
        self.assertTrue(needs_confirmation(mcpclient, both))

    def test_no_confirmation(self):
        """Test that, without patterns or confirmDestructive, no tool waits."""
        mcpclient = MCPClient(require_confirmation=None, confirm_destructive=False)
        destructive = MCPToolInfo(name="drop_table", destructive=True)
        self.assertFalse(needs_confirmation(mcpclient, destructive))


class TestNeedsApproval(MCPClientTestBase):
    """Test needs_approval(), which says which MCP tools wait for an approver of the LLMClient's account."""

    def test_patterns(self):
        """Test that only a requireApproval pattern makes a tool wait for an approver, whatever the server's hints."""
        mcpclient = MCPClient(require_approval=["send_*"])
        self.assertTrue(needs_approval(mcpclient, MCPToolInfo(name="send_email", read_only=True)))
        self.assertFalse(needs_approval(mcpclient, MCPToolInfo(name="drop_table", destructive=True)))

    def test_no_patterns(self):
        """Test that, without patterns, no tool waits for an approver."""
        self.assertFalse(needs_approval(MCPClient(require_approval=None), MCPToolInfo(name="send_email")))
        self.assertFalse(needs_approval(MCPClient(require_approval=[]), MCPToolInfo(name="send_email")))
