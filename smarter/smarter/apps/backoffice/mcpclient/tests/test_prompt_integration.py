"""
Test that an LLMClient's MCPClients' tools and instructions are injected into its prompts.

This tests the MCP toolkit's loader, through the harness, and the MCP branch of
:meth:`SmarterHarness.process_tool_call`, without calling an LLM.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import secrets
from unittest import mock

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from pydantic import SecretStr

from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailEvent
from smarter.apps.backoffice.llmtool.end_user import EndUser, end_user_context
from smarter.apps.backoffice.llmtool.toolkit_loaders import MCP, toolkit_loader
from smarter.apps.backoffice.mcpclient.connection import MCPServerConnection
from smarter.apps.backoffice.mcpclient.exceptions import SmarterMCPClientConnectionError
from smarter.apps.backoffice.prompt.models import Prompt, PromptMessage
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    BLOCKED_TOOL_RESULT_PLACEHOLDER,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
    tool_call_id_of,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientGuardrails,
    LLMClientMCPClients,
)
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, system_message, user_message
from smarter.lib.typing import required

from .base_classes import TEST_SERVER_INSTRUCTIONS, MCPClientTestBase, mock_mcp_server

SYSTEM_ROLE = "You are a helpful assistant."


class TestMCPClientPromptIntegration(MCPClientTestBase, TestPromptQueuedTasksMixin):
    """Test the injection of MCP tools into prompts."""

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name="test_mcpclient_prompt_llmclient",
            user_profile=cls.user_profile,
            description="Test LLMClient",
            version="1.0.0",
            deployed=False,
            app_name="Smarter",
        )
        cls.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=cls.user_profile,
            llmclient=cls.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.test.com",
        )

    @classmethod
    def tearDownClass(cls):
        # the harness saves the prompt's thread as PromptMessage rows, which reference the prompt.
        PromptMessage.objects.filter(prompt=cls.prompt).delete()
        cls.prompt.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.link = LLMClientMCPClients.objects.create(llmclient=self.llmclient, mcpclient=self.mcpclient)
        self.addCleanup(LLMClientMCPClients.objects.filter(llmclient=self.llmclient).delete)

    def provider(self) -> SmarterHarness:
        """Return a chat provider for the test prompt, with a system and a user message."""
        provider_orm = Provider.objects.filter(name="openai").first()
        if provider_orm is None:
            self.skipTest("the platform's openai Provider does not exist.")
        provider = SmarterHarness(
            provider=provider_orm,
            provider_name="openai",
            base_url="https://api.example.com/v1/",
            api_key=SecretStr("sk-test"),
            default_model="gpt-6-luna",
        )
        provider.prompt = self.prompt
        provider.messages = [
            system_message(SYSTEM_ROLE),
            user_message("Add 2 and 3."),
        ]
        return provider

    def test_mcpclients_for(self):
        """Test that LLMClientMCPClients.mcpclients_for() returns the active MCPClients, in order of priority."""
        second = self.new_mcpclient("test_mcpclient_second", priority=1)
        inactive = self.new_mcpclient("test_mcpclient_inactive", is_active=False)
        LLMClientMCPClients.objects.create(llmclient=self.llmclient, mcpclient=second)
        LLMClientMCPClients.objects.create(llmclient=self.llmclient, mcpclient=inactive)
        self.assertEqual(LLMClientMCPClients.mcpclients_for(self.llmclient), [second, self.mcpclient])

    def test_tools_are_added(self):
        """Test that the MCPClient's tools are added to the request, and its instructions to the system prompt."""
        provider = self.provider()
        with mock_mcp_server():
            provider.offer_toolkits([toolkit_loader(MCP)])
        function_names = [tool["function"]["name"] for tool in required(provider.tools, "provider.tools")]
        self.assertIn(f"mcp{self.mcpclient.id}_echo", function_names)
        self.assertIn(f"mcp{self.mcpclient.id}_add_numbers", function_names)
        self.assertNotIn(f"mcp{self.mcpclient.id}_secret_admin_tool", function_names)
        self.assertIn(f"mcp{self.mcpclient.id}_echo", provider.offered_functions)
        messages = required(provider.messages, "provider.messages")
        system = content_text(content_of(messages[0]))
        self.assertTrue(system.startswith(SYSTEM_ROLE))
        self.assertIn(TEST_SERVER_INSTRUCTIONS, system)
        smarter_messages = [
            content_text(content_of(message))
            for message in messages
            if role_of(message) == OpenAIMessageKeys.SMARTER_MESSAGE_KEY
        ]
        self.assertTrue(any(self.mcpclient.name in message for message in smarter_messages))

    def test_no_mcpclients(self):
        """Test that an LLMClient without MCPClients is unchanged."""
        LLMClientMCPClients.objects.filter(llmclient=self.llmclient).delete()
        provider = self.provider()
        provider.offer_toolkits([toolkit_loader(MCP)])
        self.assertIsNone(provider.toolkit_named(MCP))
        self.assertIsNone(provider.tools)
        self.assertEqual(content_text(content_of(required(provider.messages, "provider.messages")[0])), SYSTEM_ROLE)

    def test_tools_that_need_a_signed_in_user(self):
        """An anonymous session has no tool that needs to know the user, and its messages, but not the LLM, say so."""
        self.mcpclient.send_user_id = True
        self.mcpclient.save()
        self.addCleanup(type(self.mcpclient).objects.filter(pk=self.mcpclient.pk).update, send_user_id=False)
        plugin = mock.MagicMock(uses_end_user=True)
        plugin.name = "my_grades"
        function_name = f"mcp{self.mcpclient.id}_echo"
        for user in (None, EndUser(user_id="ada-1815", key="a" * 64)):
            provider = self.provider()
            provider.plugins = [plugin]
            plugin.selected.reset_mock()
            with (
                self.subTest(user=user),
                mock_mcp_server(),
                mock.patch.object(SmarterHarness, "handle_plugin_selected") as handle_plugin_selected,
                mock.patch.object(SmarterHarness, "user_profile", self.user_profile, create=True),
                end_user_context(user),
            ):
                provider.prepare_tools()
                offered = [tool["function"]["name"] for tool in provider.tools or []]
                notes = [
                    content_text(content_of(message))
                    for message in required(provider.new_messages, "provider.new_messages")
                    if role_of(message) == OpenAIMessageKeys.SMARTER_MESSAGE_KEY
                ]
                left_out = f"need a signed-in user: my_grades, {self.mcpclient.name}"
                self.assertEqual(handle_plugin_selected.called, user is not None)
                self.assertEqual(function_name in offered, user is not None)
                self.assertEqual(any(left_out in note for note in notes), user is None)

    def test_unreachable_server(self):
        """Test that an unreachable MCP server is skipped, and reported in a Smarter error message."""
        provider = self.provider()
        with mock.patch.object(
            MCPServerConnection, "discover", side_effect=SmarterMCPClientConnectionError("server is down")
        ):
            provider.offer_toolkits([toolkit_loader(MCP)])
        self.assertFalse(provider.tools)
        errors = [
            content_text(content_of(message))
            for message in required(provider.messages, "provider.messages")
            if role_of(message) == OpenAIMessageKeys.SMARTER_ERROR_KEY
        ]
        self.assertTrue(any("server is down" in error for error in errors))

    def test_process_tool_call(self):
        """Test that the LLM's call of an MCP tool runs on the MCP server, and its result is appended as a tool message."""
        provider = self.provider()
        with mock_mcp_server():
            provider.offer_toolkits([toolkit_loader(MCP)])
            provider.serialized_tool_calls = []
            tool_call = ChatCompletionMessageToolCall(
                id="call_1",
                type="function",
                function=Function(name=f"mcp{self.mcpclient.id}_add_numbers", arguments=json.dumps({"a": 2, "b": 3})),
            )
            with mock.patch.object(SmarterHarness, "handle_tool_called") as handle_tool_called:
                provider.process_tool_call(tool_call)
        tool_message = required(provider.messages, "provider.messages")[-1]
        self.assertEqual(role_of(tool_message), "tool")
        self.assertEqual(content_text(content_of(tool_message)), "5")
        self.assertEqual(tool_call_id_of(tool_message), "call_1")
        serialized = provider.serialized_tool_calls[0]
        self.assertEqual(serialized[_InternalKeys.SMARTER_MCPCLIENT_KEY]["name"], self.mcpclient.name)
        self.assertEqual(serialized[_InternalKeys.SMARTER_MCPCLIENT_KEY]["tool"], "add_numbers")
        # the charge includes the MCPClient
        self.assertEqual(
            handle_tool_called.call_args.kwargs["extra_resource_locators"], [self.mcpclient.record_locator]
        )

    def tool_guardrail(self, name: str, action: str) -> Guardrail:
        """Create a tool guardrail on the test LLMClient that matches the number 5, deleted when the test ends."""
        guardrail = Guardrail.objects.create(
            name=name,
            user_profile=self.user_profile,
            description="A tool guardrail for unit testing.",
            version="1.0.0",
            stage="tool",
            strategy="regex",
            pattern=r"\b5\b",
            config={"flags": []},
            action=action,
            replacement="[FIVE]",
        )
        self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
        self.addCleanup(GuardrailEvent.objects.filter(guardrail_id=guardrail.pk).delete)
        LLMClientGuardrails.objects.create(llmclient=self.llmclient, guardrail=guardrail)
        self.addCleanup(LLMClientGuardrails.objects.filter(llmclient=self.llmclient).delete)
        return guardrail

    def call_add_numbers(self) -> str:
        """Run the prompt's guardrails, then the LLM's call of add_numbers(2, 3), and return the tool message's content."""
        provider = self.provider()
        provider.handle_input_guardrails()
        with mock_mcp_server():
            provider.offer_toolkits([toolkit_loader(MCP)])
            provider.serialized_tool_calls = []
            tool_call = ChatCompletionMessageToolCall(
                id="call_1",
                type="function",
                function=Function(name=f"mcp{self.mcpclient.id}_add_numbers", arguments=json.dumps({"a": 2, "b": 3})),
            )
            with mock.patch.object(SmarterHarness, "handle_tool_called"):
                provider.process_tool_call(tool_call)
        tool_message = required(provider.messages, "provider.messages")[-1]
        self.assertEqual(role_of(tool_message), "tool")
        return content_text(content_of(tool_message))

    def test_tool_guardrail_redacts_the_result(self):
        """Test that a tool guardrail redacts an MCP tool's result before the LLM reads it."""
        guardrail = self.tool_guardrail("test_mcpclient_tool_redact", "redact")
        self.assertEqual(self.call_add_numbers(), "[FIVE]")
        self.assertEqual(GuardrailEvent.objects.get(guardrail=guardrail).stage, "tool")

    def test_tool_guardrail_blocks_the_result(self):
        """Test that a tool guardrail that blocks an MCP tool's result withholds it from the LLM."""
        self.tool_guardrail("test_mcpclient_tool_block", "block")
        self.assertEqual(self.call_add_numbers(), BLOCKED_TOOL_RESULT_PLACEHOLDER)

    def definition_guardrail(self, name: str, keyword: str, action: str) -> Guardrail:
        """Create a definition guardrail on the test LLMClient that matches a keyword, deleted when the test ends."""
        guardrail = Guardrail.objects.create(
            name=name,
            user_profile=self.user_profile,
            description="A definition guardrail for unit testing.",
            version="1.0.0",
            stage="definition",
            strategy="keyword",
            config={"keywords": [keyword]},
            action=action,
        )
        self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
        self.addCleanup(GuardrailEvent.objects.filter(guardrail_id=guardrail.pk).delete)
        LLMClientGuardrails.objects.create(llmclient=self.llmclient, guardrail=guardrail)
        self.addCleanup(LLMClientGuardrails.objects.filter(llmclient=self.llmclient).delete)
        return guardrail

    def offered(self) -> SmarterHarness:
        """Run the prompt's input guardrails, then offer the LLM the MCP tools, and return the provider."""
        provider = self.provider()
        provider.handle_input_guardrails()
        with mock_mcp_server():
            provider.offer_toolkits([toolkit_loader(MCP)])
        return provider

    def test_definition_guardrail_blocks_a_tool(self):
        """Test that the LLM isn't offered a tool whose description a definition guardrail blocks, and the user is told."""
        guardrail = self.definition_guardrail("test_mcpclient_definition_block", "repeat the text", "block")
        provider = self.offered()
        function_names = [tool["function"]["name"] for tool in required(provider.tools, "provider.tools")]
        self.assertNotIn(f"mcp{self.mcpclient.id}_echo", function_names)
        self.assertIn(f"mcp{self.mcpclient.id}_add_numbers", function_names)
        messages = required(provider.messages, "provider.messages")
        errors = [
            content_text(content_of(message))
            for message in messages
            if role_of(message) == OpenAIMessageKeys.SMARTER_ERROR_KEY
        ]
        self.assertTrue(any("A guardrail blocked what the" in error and "echo" in error for error in errors))
        self.assertEqual(GuardrailEvent.objects.get(guardrail=guardrail).stage, "definition")

    def test_definition_guardrail_redacts_the_instructions(self):
        """Test that the system prompt gets the server's instructions as a definition guardrail redacted them."""
        self.definition_guardrail("test_mcpclient_definition_redact", "add_numbers to add numbers", "redact")
        provider = self.offered()
        system = content_text(content_of(required(provider.messages, "provider.messages")[0]))
        self.assertNotIn(TEST_SERVER_INSTRUCTIONS, system)
        self.assertIn("[REDACTED]", system)
