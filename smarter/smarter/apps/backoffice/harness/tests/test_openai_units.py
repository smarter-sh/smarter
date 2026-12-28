"""Unit tests of SmarterHarness's error formatting, budget refusals, MCP tools and guard clauses, on a client without its handler state."""

from collections import defaultdict
from contextlib import nullcontext
from unittest.mock import MagicMock, PropertyMock, patch

import httpx
import openai
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionMessageFunctionToolCallParam,
)
from openai.types.chat.chat_completion_message_function_tool_call_param import (
    Function as FunctionParam,
)
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.harness import harness as module
from smarter.apps.backoffice.harness.base import (
    introduction,
    tool_calls,
    tools,
    validation,
)
from smarter.apps.backoffice.harness.base.request_response import (
    requests,
    responses,
)
from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.harness.lifecycle import failures as client
from smarter.apps.backoffice.harness.signals import (
    TOOL_REFUSED_BUDGET,
    TOOL_REFUSED_NOT_OFFERED,
    TOOL_REFUSED_WITHDRAWN,
)
from smarter.apps.backoffice.llmtool.extension.toolkit import ExtensionToolkit
from smarter.apps.backoffice.llmtool.plugin import toolkit as plugin_toolkit
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer
from smarter.apps.backoffice.llmtool.toolkit_loaders import (
    EXTENSIONS,
    MCP,
    toolkit_loader,
)
from smarter.apps.backoffice.mcpclient import toolkit_loader as mcp_loader
from smarter.apps.backoffice.mcpclient.toolkit import (
    MCP_INSTRUCTIONS_PREFIX,
    MCPToolkit,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    identified,
    marked,
    message_id_of,
    note_message,
    role_of,
)
from smarter.apps.backoffice.visitor.personalization.context import (
    Preference,
    VisitorProfile,
    visitor_profile_context,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.account.models.budget import SmarterBudgetExceededError
from smarter.apps.frontoffice.interview.runner import InterviewRunner
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    assistant_message,
    content_text,
    reply_message,
    system_message,
    tool_message,
    user_message,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

from .toolkits import toolkit_stand_in

PLUGIN_PREFIX = smarter_settings.function_calling_identifier_prefix


def chat_completion(content: str) -> ChatCompletion:
    """Return a ChatCompletion whose single message has the given content."""
    return ChatCompletion.model_validate(
        {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": "gpt-test",
            "choices": [
                {"index": 0, "finish_reason": "stop", "message": assistant_message(content)},
            ],
        }
    )


class TestSmarterHarnessUnits(SmarterTestBase):
    """Test SmarterHarness methods that need only a little of the handler's state."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        # the provider that its api sends requests to.
        self.client._base_url = "https://api.example.com/v1/"
        self.client._api_key = None
        self.client._provider = None
        self.client._provider_name = None
        self.client._messages = [system_message("You are a test.")]
        self.client.tools = None
        self.client.offered_toolkits = {}
        self.client.offered_functions = {}
        self.client._prompt = None
        # the model and its answer's tokens, from which the request's limit of tokens is computed.
        self.client.model = "gpt-test"
        self.client.max_completion_tokens = None
        patcher = patch.object(SmarterHarness, "append_message")
        self.append_message = patcher.start()
        self.addCleanup(patcher.stop)

    def appended(self) -> list[str]:
        contents = []
        for call in self.append_message.call_args_list:
            content = content_text(content_of(call.args[0]))
            assert isinstance(content, str), content
            contents.append(content)
        return contents

    # -------------------------------------------------------------------------
    # append_openai_error_response
    # -------------------------------------------------------------------------
    def test_error_response_with_an_embedded_error_object(self):
        """The error message is the provider's own message, without a stack trace."""
        response = chat_completion("Error code: 400 - {'error': {'message': 'bad request'}}")
        with patch.object(responses, "smarter_settings", MagicMock(debug_mode=False)):
            self.client.append_openai_error_response(response, e=ValueError("bad"))
        self.assertEqual(self.appended(), ["The LLM provider rejected the request: bad request"])
        role = role_of(self.append_message.call_args.args[0])
        self.assertEqual(role, OpenAIMessageKeys.SMARTER_ERROR_KEY)

    def test_error_response_in_debug_mode_has_details(self):
        """In debug mode, a smarter message, which the chat shows in sandbox mode only, has the details and the stack trace."""
        response = chat_completion("Error code: 400 - {'error': {'message': 'bad request'}}")
        with patch.object(responses, "smarter_settings", MagicMock(debug_mode=True)):
            self.client.append_openai_error_response(response, e=ValueError("bad"))
        error, details = self.appended()
        self.assertNotIn("Python Stack trace", error)
        self.assertIn("raised the following ValueError exception", details)
        self.assertIn('"message": "bad request"', details)
        self.assertIn("Python Stack trace", details)
        role = role_of(self.append_message.call_args.args[0])
        self.assertEqual(role, "smarter")

    def test_error_response_with_an_object_without_a_message(self):
        """An error object without a message is pretty-printed."""
        response = chat_completion("Error code: 400 - {'error': {'code': 'x'}}")
        with patch.object(responses, "smarter_settings", MagicMock(debug_mode=False)):
            self.client.append_openai_error_response(response, e=ValueError("bad"))
        self.assertIn('"code": "x"', self.appended()[0])

    def test_error_response_without_an_error_object(self):
        """A message without a parseable object is kept as is."""
        response = chat_completion("Error code: 500 - {not a python literal}")
        with patch.object(responses, "smarter_settings", MagicMock(debug_mode=False)):
            self.client.append_openai_error_response(response, e=ValueError("bad"))
        self.assertEqual(self.appended(), ["Error code: 500 - {not a python literal}"])

    def test_provider_error_text(self):
        self.assertEqual(SmarterHarness.provider_error_text({"error": {"message": "m"}}), "m")
        self.assertIsNone(SmarterHarness.provider_error_text({"error": "m"}))
        self.assertIsNone(SmarterHarness.provider_error_text({"error": {"message": ""}}))
        self.assertIsNone(SmarterHarness.provider_error_text({"error": {"message": 1}}))

    # -------------------------------------------------------------------------
    # the steps of harness()
    # -------------------------------------------------------------------------
    def test_local_completion(self):
        """A response that Smarter writes itself has the assistant's message, no tokens, and an id-based fingerprint."""
        self.client.model = "gpt-test"
        response = self.client.local_completion("guardrail_blocked", "Blocked by a guardrail.", "content_filter")
        self.assertEqual(response.id, "guardrail_blocked")
        self.assertEqual(response.model, "gpt-test")
        self.assertEqual(response.choices[0].message.role, "assistant")
        self.assertEqual(response.choices[0].message.content, "Blocked by a guardrail.")
        self.assertEqual(response.choices[0].finish_reason, "content_filter")
        usage = response.usage
        assert usage is not None
        self.assertEqual(usage.total_tokens, 0)
        fingerprint = response.system_fingerprint
        assert fingerprint is not None
        self.assertTrue(fingerprint.startswith("guardrail_blocked_"))

    def test_local_completion_without_a_model(self):
        """A response written before the prompt chose its model names an unknown model."""
        self.client.model = None
        response = self.client.local_completion("error_response", "Something went wrong.", "stop")
        self.assertEqual(response.model, "unknown")

    def test_completion_kwargs(self):
        """A request offers the prompt's tools, and its reasoning effort, only when they are set."""
        self.client.model = "gpt-test"
        self.client.temperature = 0.5
        self.client.max_completion_tokens = 256
        self.client.reasoning_effort = None
        tools = [{"type": "function", "function": {"name": "get_weather"}}]
        self.client.tools = tools
        without_tools = self.client.completion_kwargs(offer_tools=False)
        self.assertEqual(set(without_tools), {"model", "messages", "temperature", "max_completion_tokens"})
        self.client.reasoning_effort = "low"
        with_tools = self.client.completion_kwargs(offer_tools=True)
        self.assertEqual(with_tools["tools"], tools)
        self.assertEqual(with_tools["tool_choice"], "auto")
        self.assertEqual(with_tools["reasoning_effort"], "low")

    def test_final_response(self):
        """The final response is the first, until a tool round has answered."""
        first = MagicMock()
        second = MagicMock()
        self.client.first_response = first
        self.client.second_response = second
        self.client.iteration = 1
        self.assertIs(self.client.final_response(), first)
        self.client.iteration = 3
        self.assertIs(self.client.final_response(), second)

    def harness_failure(self, error: Exception) -> tuple[MagicMock, MagicMock]:
        """Run harness() with a prompt that raises ``error``, and return the mocks of the base logger and handle_prompt_failure()."""
        with (
            patch.object(SmarterHarness, "begin_prompt"),
            patch.object(SmarterHarness, "requested_decision", return_value=None),
            patch.object(SmarterHarness, "prepare_prompt", side_effect=error),
            patch.object(SmarterHarness, "handle_prompt_failure") as handle_prompt_failure,
            patch.object(SmarterHarness, "finish_prompt", return_value={}),
            patch.object(client, "base_logger") as base_logger,
        ):
            self.client.harness(MagicMock(), MagicMock(), {"messages": []})
        handle_prompt_failure.assert_called_once()
        return base_logger, handle_prompt_failure

    def test_harness_logs_an_unexpected_exception(self):
        """Smarter's own error is logged at ERROR, with the client's message, or unknown when it has none."""
        base_logger, handle_prompt_failure = self.harness_failure(RuntimeError("bug"))
        base_logger.error.assert_called_once()
        self.assertEqual(base_logger.error.call_args.args[2:], ("RuntimeError", "bug"))
        self.assertFalse(handle_prompt_failure.call_args.kwargs.get("client_error", False))
        base_logger, _ = self.harness_failure(RuntimeError(""))
        self.assertEqual(base_logger.error.call_args.args[3], "unknown")

    def test_harness_does_not_log_a_provider_error_as_unexpected(self):
        """The LLM provider's error is answered with its own status and message, and not logged as a bug."""
        base_logger, _ = self.harness_failure(openai.OpenAIError("the provider failed"))
        base_logger.error.assert_not_called()

    def test_a_provider_4xx_is_a_client_error(self):
        """The LLM provider's 4xx is the request's error, and its 5xx, or a failure without a response, is not."""
        request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
        cases = [
            (openai.NotFoundError("no such model", response=httpx.Response(404, request=request), body=None), True),
            (openai.BadRequestError("bad request", response=httpx.Response(400, request=request), body=None), True),
            (openai.InternalServerError("down", response=httpx.Response(503, request=request), body=None), False),
            (openai.APIConnectionError(request=request), False),
        ]
        for error, is_client_error in cases:
            with self.subTest(error=type(error).__name__):
                _, handle_prompt_failure = self.harness_failure(error)
                self.assertEqual(handle_prompt_failure.call_args.kwargs["client_error"], is_client_error)

    def test_handle_prompt_failure_sends_client_error(self):
        """Handle_prompt_failure() tells the chat_response_failure signal whether the failure is the request's."""
        self.client.iteration = 1
        self.client.request_meta_data = {}
        self.client.first_iteration = {}
        self.client.second_iteration = {}
        self.client.model = "gpt-test"
        with (
            patch.object(SmarterHarness, "prompt", new_callable=PropertyMock, return_value=MagicMock()),
            patch.object(client, "chat_response_failure") as chat_response_failure,
            patch.object(SmarterHarness, "handle_response"),
            patch.object(SmarterHarness, "append_openai_error_response") as append_openai_error_response,
        ):
            self.client.handle_prompt_failure(ValueError("bad"), "bad", client_error=True)
        self.assertTrue(chat_response_failure.send.call_args.kwargs["client_error"])
        response = append_openai_error_response.call_args.args[0]
        self.assertEqual(response.id, "error_response")
        self.assertEqual(response.choices[0].message.content, "bad")

    # -------------------------------------------------------------------------
    # tool_budget_refusal
    # -------------------------------------------------------------------------
    def test_budget_refusal_for_builtin_and_unknown_tools(self):
        """Extension tools and plugins that can't be found are never refused."""
        self.assertIsNone(self.client.tool_budget_refusal("ext_weather_get_weather"))
        self.assertIsNone(self.client.tool_budget_refusal(f"{PLUGIN_PREFIX}_not_a_number"))
        self.assertIsNone(self.client.tool_budget_refusal(f"{PLUGIN_PREFIX}_2147483646"))

    def test_budget_refusal_for_a_plugin(self):
        """A plugin whose budget is exceeded is refused with a json error, and is otherwise allowed."""
        plugin_meta = MagicMock(record_locator="plugin:test")
        with patch.object(plugin_toolkit.PluginMeta, "get_cached_object", return_value=plugin_meta):
            with patch.object(tools, "charge_authorization"):
                self.assertIsNone(self.client.tool_budget_refusal(f"{PLUGIN_PREFIX}_1"))
            with patch.object(tools, "charge_authorization", side_effect=SmarterBudgetExceededError("over budget")):
                refusal_text = self.client.tool_budget_refusal(f"{PLUGIN_PREFIX}_1")
        assert refusal_text is not None
        refusal = json.loads(refusal_text)
        self.assertEqual(refusal["error"], "budget_exceeded")

    def test_budget_refusal_for_an_mcp_tool(self):
        """An MCP tool's server is checked against its budget."""
        toolkit = toolkit_stand_in(MCPToolkit)
        toolkit.functions = {"mcp_tool": MagicMock()}
        toolkit.mcpclient_for.return_value = MagicMock(record_locator="mcpclient:test")
        self.client.offered_toolkits[MCP] = toolkit
        with patch.object(tools, "charge_authorization") as authorize:
            self.assertIsNone(self.client.tool_budget_refusal("mcp_tool"))
        authorize.assert_called_once()

    # -------------------------------------------------------------------------
    # tool_display_name
    # -------------------------------------------------------------------------
    def test_tool_display_name_of_a_plugin(self):
        """A plugin's symbolic function name is displayed as its PluginMeta's name."""
        plugin_meta = MagicMock()
        plugin_meta.name = "stackademy_sql"
        with patch.object(plugin_toolkit.PluginMeta, "get_cached_object", return_value=plugin_meta) as get:
            self.assertEqual(self.client.tool_display_name(f"{PLUGIN_PREFIX}_0000000016"), "stackademy_sql")
        get.assert_called_once_with(pk=16)

    # -------------------------------------------------------------------------
    # tool_call_label
    # -------------------------------------------------------------------------
    def test_tool_call_label_names_the_llmclient_and_masks_the_session(self):
        """The tool worker's label names the tool and the LLMClient, and masks the chat session's key."""
        session_key = "6f3bdd1981e0cac2de5fdc7afc2fb4e565826473a124153220e9f6bf49bca67b"
        prompt = MagicMock(spec=Prompt)
        prompt.session_key = session_key
        prompt.llmclient.name = "stackademy"
        prompt.llmclient.pk = 12
        token = tool_calls.request_id_context.set("r-123")
        self.addCleanup(tool_calls.request_id_context.reset, token)
        with patch.object(SmarterHarness, "prompt", new_callable=PropertyMock, return_value=prompt):
            label = self.client.tool_call_label("stackademy_sql")
        self.assertEqual(label.tool, "stackademy_sql")
        self.assertEqual(label.llmclient, "stackademy (12)")
        self.assertEqual(label.request_id, "r-123")
        self.assertNotIn(session_key, label.describe())
        self.assertTrue(session_key.endswith((label.session or "*").lstrip("*")))

    def test_tool_call_label_without_a_prompt(self):
        """Without a Prompt, the label names the tool only."""
        with patch.object(SmarterHarness, "prompt", new_callable=PropertyMock, return_value=None):
            label = self.client.tool_call_label("calculator")
        self.assertEqual(label.tool, "calculator")
        self.assertIsNone(label.llmclient)
        self.assertIsNone(label.session)

    # -------------------------------------------------------------------------
    # charges of plugin and tool calls
    # -------------------------------------------------------------------------
    def test_a_plugin_call_is_charged_to_the_plugin_and_its_connection_only(self):
        """
        A plugin call is charged to the plugin and its connection, not to the owner again.

        The model call's tokens were already charged to the provider, the llmclient, the user and the
        account, as its completion, so charging them again would count those tokens twice.
        """
        plugin = MagicMock()
        plugin.plugin_meta.record_locator = "pluginmeta-test"
        plugin.plugin_data.connection.record_locator = "apiconnection-test"
        self.client.input_text = "Do you offer any courses on AI?"
        with (
            patch.object(tool_calls, "chat_plugin_called"),
            patch.object(SmarterHarness, "prompt", new_callable=PropertyMock, return_value=MagicMock()),
            patch.object(tool_calls, "queue_create_prompt_plugin_usage"),
            patch.object(SmarterHarness, "_create_charge_by_type") as insert_charge,
        ):
            self.client.handle_plugin_called(plugin)
        insert_charge.assert_called_once_with(
            ["pluginmeta-test", "apiconnection-test"], ChargeTypes.PLUGIN.value, charge_user=False
        )

    def test_a_tool_call_is_charged_to_the_tools_own_resources_only(self):
        """A tool call is charged to its own resources, e.g. an MCPClient, and not at all when it has none."""
        self.client.first_iteration = defaultdict(lambda: None)
        with (
            patch.object(tool_calls, "chat_tool_called"),
            patch.object(SmarterHarness, "prompt", new_callable=PropertyMock, return_value=MagicMock()),
            patch.object(tool_calls, "queue_create_prompt_tool_call_history") as insert_tool_call,
            patch.object(SmarterHarness, "_create_charge_by_type") as insert_charge,
        ):
            self.client.handle_tool_called("mcp_tool", "{}", extra_resource_locators=["mcpclient-test"])
            insert_charge.assert_called_once_with(["mcpclient-test"], ChargeTypes.TOOL.value, charge_user=False)
            insert_charge.reset_mock()
            self.client.handle_tool_called("plugin_tool", "{}")
            insert_charge.assert_not_called()
        self.assertEqual(insert_tool_call.call_count, 2)

    def test_a_tool_call_record_says_where_it_came_from(self):
        """The record names the resource that answered, the LLM's message that made the call, and the tool's output."""
        self.client.first_iteration = defaultdict(lambda: None)
        plugin = MagicMock()
        plugin.plugin_meta.record_locator = "pluginmeta-test"
        call = ChatCompletionMessageFunctionToolCallParam(
            id="call_1", type="function", function=FunctionParam(name="f", arguments="{}")
        )
        calling = identified(assistant_message(None, tool_calls=[call]))
        with (
            patch.object(tool_calls, "chat_tool_called"),
            patch.object(SmarterHarness, "prompt", new_callable=PropertyMock, return_value=MagicMock()),
            patch.object(tool_calls, "queue_create_prompt_tool_call_history") as record,
            patch.object(SmarterHarness, "_create_charge_by_type"),
            patch.object(self.client, "_messages", [calling]),
        ):
            self.client.handle_tool_called("f", "{}", ["mcpclient-test"], tool_call_id="call_1", output="sunny")
            from_mcp = record.call_args.kwargs
            self.client.handle_tool_called("f", "{}", tool_call_id="call_2", plugin=plugin)
            from_plugin = record.call_args.kwargs
        self.assertEqual(from_mcp["resource_locator"], "mcpclient-test")
        self.assertEqual(from_mcp["message_id"], message_id_of(calling))
        self.assertEqual(from_mcp["output"], "sunny")
        self.assertEqual(from_plugin["resource_locator"], "pluginmeta-test")
        self.assertEqual(from_plugin["message_id"], "")

    def test_tool_display_name_of_unknown_tools(self):
        """Unknown functions, and plugins that can't be found, keep their function names."""
        for name in ("calculator", f"{PLUGIN_PREFIX}_not_a_number", f"{PLUGIN_PREFIX}_2147483646"):
            with self.subTest(name=name):
                self.assertEqual(self.client.tool_display_name(name), name)

    def test_tool_display_name_of_an_extension_tool(self):
        """An extension function is displayed as its tool's own name."""
        toolkit = toolkit_stand_in(ExtensionToolkit)
        toolkit.functions = {"ext_weather_get_weather": MagicMock()}
        toolkit.tool_name_for.return_value = "get_weather"
        self.client.offered_toolkits[EXTENSIONS] = toolkit
        self.assertEqual(self.client.tool_display_name("ext_weather_get_weather"), "get_weather")

    def test_tool_display_name_of_an_mcp_tool(self):
        """An MCP function is displayed as its MCP tool's name."""
        toolkit = toolkit_stand_in(MCPToolkit)
        toolkit.functions = {"mcp1_search_code": MagicMock(tool_name="search_code")}
        self.client.offered_toolkits[MCP] = toolkit
        self.assertEqual(self.client.tool_display_name("mcp1_search_code"), "search_code")

    # -------------------------------------------------------------------------
    # the MCP toolkit's loader, through the harness
    # -------------------------------------------------------------------------
    def mcp_toolkit(self) -> MagicMock:
        connected = MagicMock()
        connected.name = "weather_server"
        toolkit = MagicMock()
        toolkit.load.return_value = toolkit
        toolkit.tools = [{"type": "function", "function": {"name": "mcp_weather"}}]
        toolkit.functions = {"mcp_weather": MagicMock()}
        toolkit.system_prompt.return_value = "Use the weather server."
        toolkit.connected = [connected]
        toolkit.errors = {"down_server": "connection refused"}
        return toolkit

    def offer_mcp_tools(self, toolkit: MagicMock, with_mcpclients: bool = True):
        self.client._prompt = MagicMock(spec=Prompt)
        mcpclients = [MagicMock()] if with_mcpclients else []
        with patch(
            "smarter.apps.frontoffice.llmclient.models.LLMClientMCPClients.mcpclients_for", return_value=mcpclients
        ):
            with patch.object(mcp_loader, "MCPToolkit", return_value=toolkit):
                self.client.offer_toolkits([toolkit_loader(MCP)])

    def test_mcp_tools_and_instructions_are_added(self):
        """The MCP tools are offered, their instructions extend the system prompt, and the servers are reported."""
        self.offer_mcp_tools(self.mcp_toolkit())
        self.assertEqual(self.client.tools, [{"type": "function", "function": {"name": "mcp_weather"}}])
        self.assertTrue(self.client.is_offered("mcp_weather"))
        messages = self.client.messages
        assert messages is not None
        self.assertEqual(content_text(content_of(messages[0])), "You are a test.\n\nUse the weather server.")
        appended = self.appended()
        self.assertTrue(any("weather_server" in content for content in appended))
        self.assertTrue(any("down_server" in content for content in appended))

    def test_mcp_instructions_are_added_once(self):
        """The persisted system message, which earlier prompts extended, gets the instructions once."""
        toolkit = self.mcp_toolkit()
        toolkit.system_prompt.return_value = f'{MCP_INSTRUCTIONS_PREFIX}weather" MCP server: Use it.'
        for _ in range(3):
            self.offer_mcp_tools(toolkit)
        messages = self.client.messages
        assert messages is not None
        self.assertEqual(
            content_text(content_of(messages[0])), f"You are a test.\n\n{toolkit.system_prompt.return_value}"
        )

    def test_mcp_instructions_replace_a_system_prompt_of_only_instructions(self):
        """A system message that holds only earlier instructions is replaced by the current ones."""
        toolkit = self.mcp_toolkit()
        toolkit.system_prompt.return_value = f'{MCP_INSTRUCTIONS_PREFIX}weather" MCP server: new.'
        self.client._messages = [
            system_message(f'{MCP_INSTRUCTIONS_PREFIX}weather" MCP server: old.'),
            user_message("hi"),
        ]
        self.offer_mcp_tools(toolkit)
        messages = self.client.messages
        assert messages is not None
        self.assertEqual(content_text(content_of(messages[0])), toolkit.system_prompt.return_value)

    def test_long_history_is_capped_in_the_request(self):
        """The request leaves out the oldest turns of a long thread; the history keeps them."""
        self.client.iteration = 1
        self.client._messages = [
            system_message("You are a test."),
            user_message("x" * module.MAX_HISTORY_CHARACTERS),
            assistant_message("old answer"),
            user_message("latest"),
        ]
        messages = self.client.openai_messages
        self.assertEqual([role_of(m) for m in messages], ["system", "user"])
        self.assertEqual(content_text(content_of(messages[1])), "latest")
        self.assertEqual(len(self.client._messages), 4)

    def test_mcp_instructions_without_a_system_prompt(self):
        """Without a system message, the instructions become one."""
        self.client._messages = [user_message("hi")]
        self.offer_mcp_tools(self.mcp_toolkit())
        messages = self.client.messages
        assert messages is not None
        self.assertEqual(messages[0], system_message("Use the weather server."))

    def test_definition_guardrails_screen_the_mcp_toolkit(self):
        """The toolkit gets the LLMClient's guardrail pipeline, and its Guardrails' LLM calls are charged."""
        toolkit = self.mcp_toolkit()
        pipeline = MagicMock()
        pipeline.llmclient.record_locator = "llmclient-test"
        self.client.guardrail_pipeline = pipeline
        self.client._prompt = MagicMock(spec=Prompt)
        with (
            patch(
                "smarter.apps.frontoffice.llmclient.models.LLMClientMCPClients.mcpclients_for",
                return_value=[MagicMock()],
            ),
            patch.object(mcp_loader, "MCPToolkit", return_value=toolkit) as toolkit_class,
            patch.object(self.client, "charged_guardrail_calls", return_value=nullcontext()) as charged,
        ):
            self.client.offer_toolkits([toolkit_loader(MCP)])
        self.assertIs(toolkit_class.call_args.kwargs["guardrails"], pipeline)
        charged.assert_called_once_with("llmclient-test")
        toolkit.load.assert_called_once_with()
        self.assertIs(self.client.toolkit_named(MCP), toolkit)

    def test_blocked_mcp_definitions_are_reported(self):
        """The user is told which tools a definition Guardrail left out."""
        toolkit = self.mcp_toolkit()
        toolkit.withheld = {}
        toolkit.blocked = {"weather_server": ["forecast", "instructions"]}
        self.offer_mcp_tools(toolkit)
        expected = "A guardrail blocked what the weather_server MCP server says about forecast, instructions"
        self.assertTrue(any(expected in content for content in self.appended()))

    def test_no_mcp_clients(self):
        """Without MCP clients, or without a prompt, there's no toolkit."""
        self.offer_mcp_tools(self.mcp_toolkit(), with_mcpclients=False)
        self.assertIsNone(self.client.toolkit_named(MCP))
        self.client._prompt = None
        self.client.offer_toolkits([toolkit_loader(MCP)])
        self.assertIsNone(self.client.toolkit_named(MCP))

    # -------------------------------------------------------------------------
    # guard clauses
    # -------------------------------------------------------------------------
    def test_new_messages(self):
        """New_messages is empty without messages, and falls back to every message when the flag is missing."""
        self.client._messages = None
        self.assertEqual(self.client.new_messages, [])
        self.client._messages = [user_message("hi")]
        self.assertEqual(self.client.new_messages, self.client._messages)

    def test_process_tool_call_errors(self):
        """A tool call must be a function tool call, of an available function."""
        with self.assertRaises(SmarterValueError):
            self.client.process_tool_call({"not": "a tool call"})  # type: ignore[arg-type]
        tool_call = ChatCompletionMessageToolCall(
            id="call_1", type="function", function=Function(name="no_such_function", arguments="{}")
        )
        with patch.object(tool_calls.llm_tool_refused, "send") as refused:
            with self.assertRaises(SmarterConfigurationError):
                self.client.process_tool_call(tool_call)
        refused.assert_called_once_with(
            sender=self.client.process_tool_call,
            prompt=self.client.prompt,
            function_name="no_such_function",
            reason=TOOL_REFUSED_NOT_OFFERED,
        )

    def test_prep_second_request_needs_a_dict(self):
        self.client.second_iteration = None
        with self.assertRaises(SmarterValueError):
            self.client.prep_second_request()

    def test_second_request_offers_no_tools(self):
        """
        Test that only the first request offers tools, so the LLM can't chain one tool call on another's result.

        LLMClients that need several tools must ask for them together, in the first response, as
        llmclient-weather.yaml does. Update that prompt if this changes.
        """
        self.prep_first_request([{"type": "function", "function": {"name": "get_weather", "description": "Weather."}}])
        self.assertIn("tools", self.client.first_iteration["request"])
        self.client.second_iteration = {}
        self.client.prep_second_request()
        self.assertNotIn("tools", self.client.second_iteration["request"])
        self.assertNotIn("tool_choice", self.client.second_iteration["request"])

    def test_handle_response_needs_a_response_with_usage(self):
        """Handle_response needs a response, and the response needs usage."""
        self.client.iteration = 1
        self.client.first_response = None
        with self.assertRaises(SmarterValueError):
            self.client.handle_response()
        self.client.first_response = chat_completion("hi")
        with self.assertRaises(SmarterValueError):
            self.client.handle_response()

    def test_markdown_instructions_are_added_to_the_system_prompt(self):
        """The request's system prompt says that responses may use Markdown, without changing the history."""
        self.client.iteration = 1
        history: list[SmarterThreadMessage] = [
            marked(system_message("You are a test."), False),
            marked(user_message("hello"), True),
        ]
        self.client._messages = history
        messages = self.client.openai_messages
        self.assertEqual(content_text(content_of(messages[0])), f"You are a test.\n\n{module.MARKDOWN_SYSTEM_PROMPT}")
        self.assertEqual(messages[1], user_message("hello"))
        self.assertEqual(content_of(history[0]), "You are a test.")

    def test_markdown_instructions_without_a_system_prompt(self):
        """A thread without a system prompt gets one, with the Markdown instructions."""
        messages = SmarterHarness.add_markdown_system_prompt([user_message("hello")])
        self.assertEqual(messages[0], system_message(module.MARKDOWN_SYSTEM_PROMPT))
        self.assertEqual(len(messages), 2)

    def test_markdown_instructions_are_added_once(self):
        """A system prompt that already has the Markdown instructions is unchanged."""
        messages: list[SmarterThreadMessage] = [system_message(module.MARKDOWN_SYSTEM_PROMPT)]
        self.assertEqual(SmarterHarness.add_markdown_system_prompt(messages), messages)

    def test_a_visitor_profile_is_added_to_the_system_prompt(self):
        """A profiled visitor's request gets the summary of their profile, which the history never keeps."""
        history: list[SmarterThreadMessage] = [
            marked(system_message("You are a test."), False),
            marked(user_message("hello"), True),
        ]
        self.client._messages = history
        profile = VisitorProfile(
            llmclient_id=1, visitor_id=2, preferences=(Preference(trait="tone", value="warm", likes=2, dislikes=0),)
        )
        with visitor_profile_context(profile):
            system = content_text(content_of(self.client.openai_messages[0]))
            with patch.object(SmarterHarness, "personalization_paused", return_value=True):
                paused = content_text(content_of(self.client.openai_messages[0]))
        self.assertIn("- They liked: tone warm.", system)
        self.assertIn(module.MARKDOWN_SYSTEM_PROMPT, system)
        self.assertNotIn("tone warm", paused)
        self.assertEqual(content_of(history[0]), "You are a test.")

    def test_personalization_pauses_during_an_interview(self):
        """An Interview's questions are the same for everyone: a profile applies only once the session's run is over."""
        runner = InterviewRunner(self.client)
        self.enterContext(patch.object(SmarterHarness, "interview", runner))
        with patch.object(InterviewRunner, "interview_of_prompt", return_value=None):
            self.assertFalse(self.client.personalization_paused())
        with patch.object(InterviewRunner, "interview_of_prompt", return_value=MagicMock()):
            self.assertTrue(self.client.personalization_paused())
            runner.run = MagicMock(is_over=False)
            self.assertTrue(self.client.personalization_paused())
            runner.run = MagicMock(is_over=True)
            self.assertFalse(self.client.personalization_paused())

    def test_a_profile_that_has_learned_nothing_adds_nothing(self):
        self.client._messages = [system_message("You are a test."), user_message("hello")]
        with visitor_profile_context(VisitorProfile(llmclient_id=1, visitor_id=2)):
            self.assertIsNone(self.client.visitor_profile_summary())

    def test_provider_messages_leave_out_smarter_content(self):
        """Smarter's own messages and fields are never sent to the LLM provider."""
        messages = [
            marked(system_message("You are a test."), False),
            marked(note_message("Prompt configuration: ..."), False),
            marked(user_message("hello"), False),
            marked(note_message("it failed", role=OpenAIMessageKeys.SMARTER_ERROR_KEY), True),
            marked(assistant_message("hi"), True),
        ]
        result = module.provider_messages(messages)
        self.assertEqual([role_of(message) for message in result], ["system", "user", "assistant"])
        self.assertNotIn(OpenAIMessageKeys.SMARTER_IS_NEW_KEY, str(result))
        self.assertIn(module.MARKDOWN_SYSTEM_PROMPT, content_text(content_of(result[0])))
        # the history is unchanged
        self.assertEqual(content_text(content_of(messages[0])), "You are a test.")
        self.assertIn(OpenAIMessageKeys.SMARTER_IS_NEW_KEY, messages[2])

    def test_provider_messages_pair_tool_calls(self):
        """A tool reply without its tool call is left out, as OpenAI requires."""
        messages: list[SmarterThreadMessage] = [
            user_message("hello"),
            tool_message("orphan", tool_call_id="call_1"),
        ]
        result = module.provider_messages(messages)
        self.assertEqual([role_of(message) for message in result], ["system", "user"])

    def test_messages_must_be_a_list(self):
        """The request messages need a message list."""
        self.client._messages = None
        with self.assertRaises(SmarterValueError):
            _ = self.client.openai_messages

    # -------------------------------------------------------------------------
    # prep_first_request: Smarter UI messages for the tools presented
    # -------------------------------------------------------------------------
    def prep_first_request(self, tools: list):
        self.client.tools = tools
        self.client.first_iteration = {}
        self.client.iteration = 1
        properties = {
            "base_url": "https://api.example.com/v1/",
            "api_key": "sk-test",
            "model": "gpt-test",
            "openai_messages": [],
            "provider_name": "test",
            "temperature": 0.5,
            "max_completion_tokens": 100,
            "prompt": None,
        }
        patchers = [
            patch.object(SmarterHarness, name, new_callable=PropertyMock, return_value=value)
            for name, value in properties.items()
        ]
        patchers.append(patch.object(requests, "chat_request"))
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.prep_first_request()

    def test_the_configuration_note_shows_where_requests_are_sent(self):
        """The note about the prompt's settings names the url of the Provider's own api."""
        urls = {
            "openai-chat-completions": "https://api.example.com/v1/chat/completions",
            "anthropic-messages": "https://api.example.com/v1/messages",
        }
        for api, url in urls.items():
            with self.subTest(api=api):
                provider = MagicMock(api=api, pk=None)
                with (
                    patch.object(SmarterHarness, "provider", new_callable=PropertyMock, return_value=provider),
                    patch.object(self.client, "append_note") as append_note,
                ):
                    self.prep_first_request([])
                note = append_note.call_args_list[0].args[0]
                self.assertIn(f"url={url} ", note)

    def test_tools_are_presented(self):
        """Each tool is presented with its inputs, and incomplete tool definitions are tolerated."""
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "Get the weather.",
                    "parameters": {
                        "properties": {
                            "location": {"description": "A city."},
                            "unit": {"enum": ["Celsius", "Fahrenheit"]},
                        }
                    },
                },
            },
            {"type": "function", "function": {}},
            {},
        ]
        self.prep_first_request(tools)
        presented = [content for content in self.appended() if content.startswith("Tool presented")]
        self.assertEqual(len(presented), 3)
        self.assertIn("location: A city., unit: Celsius, Fahrenheit", presented[0])

    def test_a_plugin_is_presented_by_its_name(self):
        """A plugin's tool is presented by its PluginMeta's name, and its definition keeps its function name."""
        function_name = f"{PLUGIN_PREFIX}_0000000022"
        plugin_meta = MagicMock()
        plugin_meta.name = "stackademy_api"
        tools = [{"type": "function", "function": {"name": function_name, "description": "Stackademy's api."}}]
        with patch.object(plugin_toolkit.PluginMeta, "get_cached_object", return_value=plugin_meta):
            self.prep_first_request(tools)
        presented = [content for content in self.appended() if content.startswith("Tool presented")]
        self.assertEqual(len(presented), 1)
        self.assertTrue(presented[0].startswith("Tool presented: stackademy_api() - Stackademy's api."), presented[0])
        self.assertIn(f'"name": "{function_name}"', presented[0])

    def test_a_called_plugin_is_named_by_its_name(self):
        """The tool call's message names a plugin by its PluginMeta's name, and its json keeps its function name."""
        function_name = f"{PLUGIN_PREFIX}_0000000022"
        tool_call = self.tool_call(function_name, '{"course": "CS210"}')
        with patch.object(SmarterHarness, "provider_name", new_callable=PropertyMock, return_value="openai"):
            self.client.append_message_tool_called(tool_call, tool_name="stackademy_api")
            self.client.append_message_tool_called(tool_call)
        named, unnamed = self.appended()
        self.assertTrue(named.startswith('openai called this tool: stackademy_api({"course": "CS210"})'), named)
        self.assertIn(f'"name": "{function_name}"', named)
        self.assertTrue(unnamed.startswith(f"openai called this tool: {function_name}("), unnamed)

    def test_process_tool_call_names_a_plugin_by_its_name(self):
        """Process_tool_call() passes the plugin's name, not its function name, to the tool call's message."""
        plugin_meta = MagicMock()
        plugin_meta.name = "stackademy_api"
        with patch.object(plugin_toolkit.PluginMeta, "get_cached_object", return_value=plugin_meta):
            # refused by a budget, so that the plugin isn't called.
            self.process(f"{PLUGIN_PREFIX}_0000000022", refusal="over budget")
        # process() replaced append_message_tool_called with a mock.
        SmarterHarness.append_message_tool_called.assert_called_once()  # type: ignore[attr-defined]
        kwargs = SmarterHarness.append_message_tool_called.call_args.kwargs  # type: ignore[attr-defined]
        self.assertEqual(kwargs["tool_name"], "stackademy_api")

    def test_tool_definition_must_be_a_dict(self):
        with self.assertRaises(SmarterValueError):
            self.prep_first_request([{"type": "function", "function": "not a dict"}])

    # -------------------------------------------------------------------------
    # guards
    # -------------------------------------------------------------------------
    def test_responses_need_a_chat_completion_message(self):
        response = MagicMock()
        response.choices[0].message.model_dump_json.return_value = "{}"
        response.model_dump_json.return_value = "{}"
        with self.assertRaises(SmarterConfigurationError):
            self.client.append_openai_response(response)
        with self.assertRaises(SmarterConfigurationError):
            self.client.append_openai_error_response(response, e=ValueError("bad"))

    def test_a_response_that_calls_tools_keeps_its_counts(self):
        """Test that the LLM's message that calls tools keeps its token counts in the thread, and an answer doesn't."""
        usage = {"prompt_tokens": 666, "completion_tokens": 23, "total_tokens": 689}
        function = Function(name="add_numbers", arguments="{}")
        tool_call = ChatCompletionMessageToolCall(id="call_add", type="function", function=function)
        calls = chat_completion("ignored")
        calls.choices[0].message = reply_message(tool_calls=[tool_call])
        calls.usage = CompletionUsage.model_validate(usage)
        answer = chat_completion("5")
        answer.usage = CompletionUsage.model_validate(usage)
        self.client.append_openai_response(calls)
        self.client.append_openai_response(answer)
        # setUp patched append_message, which receives each message that would join the thread.
        messages = [call.args[0] for call in self.append_message.call_args_list]
        self.assertEqual(messages[0][OpenAIMessageKeys.SMARTER_USAGE_KEY], usage)  # type: ignore[typeddict-item]
        self.assertNotIn(OpenAIMessageKeys.SMARTER_USAGE_KEY, messages[1])

    def test_handle_completion_needs_a_response(self):
        self.client.second_iteration = None
        with self.assertRaises(SmarterValueError):
            self.client.handle_completion()
        self.client.second_iteration = {}
        self.client.first_iteration = {}
        with self.assertRaises(SmarterValueError):
            self.client.handle_completion()

    def test_handle_plugin_selected_guards(self):
        plugin = MagicMock()
        with patch.object(SmarterHarness, "messages", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SmarterValueError):
                self.client.handle_plugin_selected(plugin)
        with self.assertRaises(SmarterValueError):
            self.client.handle_plugin_selected(plugin)

    # -------------------------------------------------------------------------
    # process_tool_call
    # -------------------------------------------------------------------------
    def tool_call(self, name: str, arguments: str = "{}") -> ChatCompletionMessageToolCall:
        return ChatCompletionMessageToolCall(
            id="call_1", type="function", function=Function(name=name, arguments=arguments)
        )

    def process(self, name: str, function=None, refusal=None, **properties):
        """Process a tool call of ``name``, with the client's tool-call bookkeeping replaced."""
        # the call's function was offered in this prompt; the toolkits decide who answers it.
        self.client.offered_functions = {name: function or MagicMock()}
        self.client.serialized_tool_calls = []
        patchers = [
            patch.object(SmarterHarness, "append_message_tool_called"),
            patch.object(SmarterHarness, "handle_tool_called"),
            patch.object(SmarterHarness, "tool_budget_refusal", return_value=refusal),
        ]
        patchers += [
            patch.object(SmarterHarness, key, new_callable=PropertyMock, return_value=value)
            for key, value in properties.items()
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.process_tool_call(self.tool_call(name))

    def extension_toolkit(self, result) -> MagicMock:
        """Give the client an extension toolkit whose one tool, ext_calculator_calculator, returns ``result``."""
        toolkit = toolkit_stand_in(ExtensionToolkit)
        toolkit.call.return_value = result
        toolkit.extension_for.return_value = MagicMock(
            pk=3, slug="calculator", installed_version=MagicMock(version="1.0.0")
        )
        toolkit.tool_name_for.return_value = "calculator"
        toolkit.functions = {"ext_calculator_calculator": MagicMock(tool=MagicMock(cache_ttl=0))}
        self.client.offered_toolkits[EXTENSIONS] = toolkit
        return toolkit

    def test_extension_tool_call_with_a_json_response(self):
        """An extension tool's result is returned to the LLM as JSON, and its extension is recorded."""
        self.extension_toolkit({"result": 2})
        self.process("ext_calculator_calculator")
        serialized_tool_calls = self.client.serialized_tool_calls
        assert serialized_tool_calls is not None
        serialized = serialized_tool_calls[0]
        self.assertEqual(serialized["function_name"], "ext_calculator_calculator")
        self.assertEqual(
            serialized["smarter_extension"], {"id": 3, "slug": "calculator", "version": "1.0.0", "tool": "calculator"}
        )
        self.assertEqual(content_text(content_of(self.append_message.call_args.args[0])), json.dumps({"result": 2}))

    def test_extension_tool_call_is_charged_to_its_extension(self):
        """An extension tool's call is charged to its Extension, as an MCPClient's is, for its usage reports."""
        toolkit = self.extension_toolkit({"result": 2})
        toolkit.extension_for.return_value.record_locator = "extension-test"
        self.process("ext_calculator_calculator")
        handle_tool_called = SmarterHarness.handle_tool_called
        self.assertEqual(
            handle_tool_called.call_args.kwargs["extra_resource_locators"], ["extension-test"]  # type: ignore[attr-defined]
        )

    def test_tool_call_refused_by_a_budget(self):
        function = MagicMock()
        with patch.object(tool_calls.llm_tool_refused, "send") as refused:
            self.process("calculator", function=function, refusal="over budget")
        function.assert_not_called()
        self.assertEqual(content_text(content_of(self.append_message.call_args.args[0])), "over budget")
        refused.assert_called_once_with(
            sender=self.client.process_tool_call,
            prompt=self.client.prompt,
            function_name="calculator",
            reason=TOOL_REFUSED_BUDGET,
        )

    def test_a_call_of_a_withdrawn_tool_is_refused_by_its_toolkit(self):
        """A tool withdrawn after a tool's result stays offered: its toolkit answers the call, and it is signalled."""
        # the request offers another tool, so remember's tool left it.
        self.client.tools = [{"type": "function", "function": {"name": "forget"}}]
        refusal = ToolCallAnswer(output="Facts are saved only from your own messages.")
        with (
            patch.object(SmarterHarness, "answer_tool_call", return_value=refusal),
            patch.object(tool_calls.llm_tool_refused, "send") as refused,
        ):
            self.process("remember")
        refused.assert_called_once_with(
            sender=self.client.process_tool_call,
            prompt=self.client.prompt,
            function_name="remember",
            reason=TOOL_REFUSED_WITHDRAWN,
        )
        self.assertEqual(
            content_text(content_of(self.append_message.call_args.args[0])),
            "Facts are saved only from your own messages.",
        )

    def test_tool_signals_carry_the_tool_display_name(self):
        """The tool signals of a tool call carry its display name, for progress messages."""
        with (
            patch.object(SmarterHarness, "tool_display_name", return_value="Calculator") as display_name,
            patch.object(tool_calls.llm_tool_requested, "send") as requested,
            patch.object(tool_calls.llm_tool_responded, "send") as responded,
        ):
            self.extension_toolkit("2")
            self.process("ext_calculator_calculator")
        display_name.assert_called_once_with("ext_calculator_calculator")
        self.assertEqual(requested.call_args.kwargs["tool_name"], "Calculator")
        self.assertEqual(responded.call_args.kwargs["tool_name"], "Calculator")

    def test_tool_signals_carry_the_prompt(self):
        """Who receives a tool call's signals can tell which prompt it belongs to."""
        with (
            patch.object(tool_calls.llm_tool_requested, "send") as requested,
            patch.object(tool_calls.llm_tool_responded, "send") as responded,
        ):
            self.extension_toolkit("2")
            self.process("ext_calculator_calculator")
        for signal in (requested, responded):
            self.assertIn("prompt", signal.call_args.kwargs)
            self.assertIs(signal.call_args.kwargs["prompt"], self.client.prompt)

    def test_unrecognized_function(self):
        with self.assertRaises(SmarterConfigurationError):
            self.process("not_a_function")

    def test_plugin_tool_call_guards(self):
        """A plugin tool call needs the plugin, and the LLMClient owner's user profile, from which its account follows."""
        with self.assertRaises(SmarterConfigurationError):
            self.process(f"{PLUGIN_PREFIX}_2147483646")
        with patch.object(plugin_toolkit.PluginMeta, "get_cached_object", return_value=MagicMock()):
            for properties in (
                {"user_profile": None},
                {"user_profile": MagicMock()},
            ):
                with self.subTest(properties=list(properties)):
                    with self.assertRaises(SmarterConfigurationError):
                        self.process(f"{PLUGIN_PREFIX}_1", **properties)


class TestChatProviderBaseUnits(SmarterTestBase):
    """Test ChatProviderBase's validation and request helpers, on a client without its handler state."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        # the provider that its api sends requests to.
        self.client._base_url = "https://api.example.com/v1/"
        self.client._api_key = None
        self.client._provider = None
        self.client._provider_name = None
        self.client._default_model = None

    def patch_properties(self, **values) -> None:
        for name, value in values.items():
            patcher = patch.object(SmarterHarness, name, new_callable=PropertyMock, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_prune_empty_values(self):
        self.assertEqual(
            self.client.prune_empty_values({"a": None, "b": {"c": None, "d": 1}, "e": [1, None]}),
            {"b": {"d": 1}, "e": [1]},
        )
        with self.assertRaises(SmarterValueError):
            self.client.prune_empty_values(["not", "a", "dict"])  # type: ignore[arg-type]

    def test_validate_requires_each_property(self):
        """Validate() names the first missing property, then rejects a model that isn't valid."""
        required = {
            "prompt": MagicMock(),
            "data": {"messages": []},
            "user": MagicMock(),
            "default_model": "gpt-test",
            "default_system_role": "You are a test.",
            "default_temperature": 0.5,
            "default_max_tokens": 100,
        }
        for missing in required:
            with self.subTest(missing=missing):
                values = {**required, missing: None}
                with patch.multiple(
                    SmarterHarness,
                    **{name: PropertyMock(return_value=value) for name, value in values.items()},
                ):
                    with self.assertRaises(SmarterValueError):
                        self.client.validate()
        with patch.multiple(
            SmarterHarness,
            valid_chat_completion_models=PropertyMock(return_value=["another-model"]),
            provider_name=PropertyMock(return_value="test-provider"),
            api_key=PropertyMock(return_value="sk-test"),
            **{name: PropertyMock(return_value=value) for name, value in required.items()},
        ):
            with self.assertRaises(SmarterValueError):
                self.client.validate()

    def test_validate_requires_an_api_key(self):
        """A Provider without an API key, e.g. a built-in one whose key is not set, fails with how to set it."""
        required = {
            "prompt": MagicMock(),
            "data": {"messages": []},
            "user": MagicMock(),
            "default_model": "gpt-test",
            "default_system_role": "You are a test.",
            "default_temperature": 0.5,
            "default_max_tokens": 100,
        }
        # a built-in Provider names its bootstrap secret; another one, the Secret that its manifest names.
        for provider_name, expected, api_key in (
            ("openai", "openai_api_key", None),
            ("googleai", "gemini_api_key", ""),
            ("custom", "the API key Secret that its manifest names", "SET-ME-PLEASE"),
        ):
            with (
                self.subTest(provider=provider_name),
                patch.multiple(
                    SmarterHarness,
                    provider_name=PropertyMock(return_value=provider_name),
                    api_key=PropertyMock(return_value=api_key),
                    **{name: PropertyMock(return_value=value) for name, value in required.items()},
                ),
                patch.object(validation, "logger") as logger,
            ):
                with self.assertRaises(SmarterConfigurationError) as context:
                    self.client.validate()
                self.assertIn(expected, str(context.exception))
                self.assertIn("API key Secret", str(context.exception))
                self.assertNotIn("SMARTER_APP_PROVIDER_", str(context.exception))
                self.assertNotIn("docker exec smarter-api", str(context.exception))
                self.assertIn(expected, logger.error.call_args.args[0])
                if provider_name == "custom":
                    self.assertNotIn("bootstrap", str(context.exception))

    def test_default_model_from_the_provider(self):
        self.patch_properties(provider=MagicMock(default_model="provider-model"))
        self.assertEqual(self.client.default_model, "provider-model")
        patch.stopall()
        self.patch_properties(provider=None)
        self.assertIsNone(self.client.default_model)

    def test_get_input_text_prompt_errors(self):
        for input_text in ("", 5):
            with (
                self.subTest(input_text=input_text),
                patch(
                    "smarter.apps.backoffice.harness.base.message_thread.parse_request",
                    return_value=(None, input_text),
                ),
            ):
                with self.assertRaises(SmarterValueError):
                    self.client.get_input_text_prompt({"input_text": "x"})

    def test_get_message_thread_adds_the_date_time_once(self):
        """A message thread without a system prompt gets the LLMClient's system role, with one date/time line."""
        llmclient = MagicMock(default_system_role="You are a test.")
        llmclient.default_system_role_enhanced = f"{introduction.get_date_time_string()}You are a test."
        for prompt, expected in (
            (MagicMock(llmclient=llmclient), "You are a test."),
            (MagicMock(llmclient=None), ""),
        ):
            with self.subTest(expected=expected):
                patch.stopall()
                self.patch_properties(prompt=prompt)
                messages = self.client.get_message_thread({"messages": [user_message("hi")]})
                system_role = content_text(content_of(messages[0]))
                self.assertEqual(role_of(messages[0]), "system")
                self.assertEqual(system_role.count("The current date/time is"), 1)
                self.assertTrue(system_role.endswith(expected))
