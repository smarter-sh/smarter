"""
Test that a prompt pauses before an MCP tool call that the user must allow, and continues with the user's answer.

This tests :class:`~smarter.apps.backoffice.harness.base.confirmations.ConfirmationsMixin`,
with the test MCP server, without calling an LLM. The test server's ``add_numbers`` is not
marked read-only, so it waits by default, and ``echo`` is, so it doesn't.
"""

import secrets
from typing import Optional
from unittest import mock

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from openai.types.completion_usage import CompletionUsage
from pydantic import SecretStr

from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailEvent
from smarter.apps.backoffice.guardrail.services import GuardrailPipeline
from smarter.apps.backoffice.harness.base.confirmations import (
    DECLINED,
    declined_text,
)
from smarter.apps.backoffice.harness.base.const import (
    BLOCKED_TOOL_CALL_PLACEHOLDER,
)
from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.harness.signals import (
    WAITS_FOR_USER,
    llm_tool_confirmation_answered,
    llm_tool_confirmation_requested,
    prompt_paused,
    prompt_resumed,
)
from smarter.apps.backoffice.llmtool.plugin.tests.base_classes import capture_signal
from smarter.apps.backoffice.llmtool.toolkit_loaders import MCP, toolkit_loader
from smarter.apps.backoffice.prompt.contract.builders import prompt_result_v2
from smarter.apps.backoffice.prompt.contract.models import PromptChatApiToolDecision
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    pending_tool_calls,
    role_of,
    tool_call_id_of,
    with_usage,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientMCPClients
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    assistant_message_of,
    content_text,
    reply_message,
    system_message,
    user_message,
)
from smarter.lib.typing import required

from .base_classes import MCPClientTestBase, mock_mcp_server


class TestPromptConfirmations(MCPClientTestBase, TestPromptQueuedTasksMixin):
    """Test the pause before an MCP tool call that waits for the user, and the prompt that answers it."""

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name="test_mcpclient_confirmations_llmclient",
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
        cls.prompt.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        LLMClientMCPClients.objects.create(llmclient=self.llmclient, mcpclient=self.mcpclient)
        self.addCleanup(LLMClientMCPClients.objects.filter(llmclient=self.llmclient).delete)

    def provider(self, messages: list[SmarterThreadMessage]) -> SmarterHarness:
        """Return a chat provider for the test prompt, with the messages given, and the MCP tools loaded."""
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
        provider.messages = messages
        with mock_mcp_server():
            provider.offer_toolkits([toolkit_loader(MCP)])
        provider.serialized_tool_calls = []
        return provider

    def tool_call(self, call_id: str, tool: str, arguments: dict) -> ChatCompletionMessageToolCall:
        """Return the LLM's call of one of the test server's tools."""
        function = Function(name=f"mcp{self.mcpclient.id}_{tool}", arguments=json.dumps(arguments))
        call = ChatCompletionMessageToolCall(id=call_id, type="function", function=function)
        return call

    def paused_thread(
        self, *tool_calls: ChatCompletionMessageToolCall, usage: Optional[CompletionUsage] = None
    ) -> list[SmarterThreadMessage]:
        """
        Return a thread whose last message is the LLM's request for the tool calls given, none of them answered.

        :param usage: The token counts that the request keeps, as the prompt that paused saved them, if any.
        """
        request: SmarterThreadMessage = assistant_message_of(reply_message(tool_calls=list(tool_calls)))
        if usage is not None:
            request = with_usage(request, usage)
        thread: list[SmarterThreadMessage] = [
            system_message("You are a helpful assistant."),
            user_message("Add 2 and 3, then repeat hi."),
            request,
        ]
        return thread

    def tool_messages(self, provider: SmarterHarness) -> list[SmarterThreadMessage]:
        """Return the provider's tool messages."""
        messages = required(provider.messages, "provider.messages")
        tool_messages = [message for message in messages if role_of(message) == OpenAIMessageKeys.TOOL_MESSAGE_KEY]
        return tool_messages

    def test_pauses_before_the_call(self):
        """Test that the calls before one that waits are answered, and that the prompt pauses at it, and says so."""
        echo = self.tool_call("call_echo", "echo", {"text": "hi"})
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(echo, add))
        provider.prompt_cacheable = True
        with (
            mock_mcp_server(),
            mock.patch.object(SmarterHarness, "handle_tool_called"),
            capture_signal(llm_tool_confirmation_requested) as requested,
        ):
            answered = provider.answer_tool_calls([echo, add])
        self.assertFalse(answered)
        self.assertEqual([tool_call_id_of(message) for message in self.tool_messages(provider)], ["call_echo"])
        confirmation = required(provider.confirmation, "provider.confirmation")
        self.assertEqual(confirmation.toolCallId, "call_add")
        self.assertEqual(confirmation.server, self.mcpclient.name)
        self.assertEqual(confirmation.tool, "add_numbers")
        self.assertEqual(confirmation.arguments, {"a": 2, "b": 3})
        self.assertFalse(provider.prompt_cacheable)
        notes = [
            content_text(content_of(m))
            for m in required(provider.messages, "messages")
            if role_of(m) == OpenAIMessageKeys.SMARTER_MESSAGE_KEY
        ]
        self.assertTrue(any("Waiting for you to allow add_numbers" in note for note in notes))
        self.assertEqual(requested[0][OpenAIMessageKeys.TOOL_CALL_ID], "call_add")
        # the thread is saved with the call unanswered.
        pending = pending_tool_calls(required(provider.messages, "provider.messages"))
        self.assertEqual([call["id"] for call in pending], ["call_add"])

    def test_the_response_carries_the_confirmation(self):
        """Test that the chat api's result carries the call that waits."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(add))
        with mock_mcp_server():
            provider.answer_tool_calls([add])
        provider.first_iteration[_InternalKeys.RESPONSE_KEY] = {"id": "x", "choices": []}
        completion = provider.handle_completion()
        response = {"statusCode": 200, "body": json.dumps(completion)}
        data, error, status = prompt_result_v2(response)
        self.assertIsNone(error)
        self.assertEqual(status, 200)
        self.assertEqual(data["confirmation"]["toolCallId"], "call_add")
        self.assertEqual(data["confirmation"]["tool"], "add_numbers")

    def test_allow_runs_the_call(self):
        """Test that allow runs the call that waits, then the rest of its round."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        echo = self.tool_call("call_echo", "echo", {"text": "hi"})
        provider = self.provider(self.paused_thread(add, echo))
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="allow")
        with (
            mock_mcp_server(),
            mock.patch.object(SmarterHarness, "handle_tool_called"),
            capture_signal(llm_tool_confirmation_answered) as answers,
        ):
            answered = provider.resume_tool_round(decision)
        self.assertTrue(answered)
        tool_messages = self.tool_messages(provider)
        self.assertEqual([tool_call_id_of(message) for message in tool_messages], ["call_add", "call_echo"])
        self.assertEqual(content_text(content_of(tool_messages[0])), "5")
        self.assertEqual(answers[0]["decision"], "allow")
        self.assertIsNone(provider.confirmation)

    def charges_of_allowing(self, thread: list[SmarterThreadMessage]) -> list:
        """Allow the call call_add that the thread waits for, and return the charges that it queues."""
        provider = self.provider(thread)
        provider.prompting_user_profile = self.user_profile
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="allow")
        target = "smarter.apps.backoffice.harness.base.charges.queue_create_charge"
        with mock_mcp_server(), mock.patch(target) as queue_create_charge:
            provider.first_iteration[_InternalKeys.REQUEST_KEY] = {}
            provider.first_iteration[_InternalKeys.RESPONSE_KEY] = {}
            provider.resume_tool_round(decision)
        charged = queue_create_charge.call_args_list
        return charged

    def test_the_allowed_call_is_charged_with_the_tokens_that_chose_it(self):
        """Test that the call that the person allows charges its MCPClient the tokens of the model call that chose it."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        usage = CompletionUsage(prompt_tokens=666, completion_tokens=23, total_tokens=689)
        charged = self.charges_of_allowing(self.paused_thread(add, usage=usage))
        self.assertEqual(len(charged), 1)
        self.assertEqual(charged[0].args[0], self.mcpclient.record_locator)
        self.assertEqual(charged[0].args[2:5], (666, 23, 689))

    def test_an_older_thread_charges_zero_tokens(self):
        """Test that the allowed call of a thread saved before the counts were kept is charged, with zero tokens."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        charged = self.charges_of_allowing(self.paused_thread(add))
        self.assertEqual(len(charged), 1)
        self.assertEqual(charged[0].args[2:5], (0, 0, 0))

    def test_deny_declines_the_call(self):
        """Test that deny tells the LLM that the user declined the call, which doesn't run."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(add))
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="deny")
        with mock.patch.object(SmarterHarness, "process_tool_call") as process_tool_call:
            answered = provider.resume_tool_round(decision)
        self.assertTrue(answered)
        process_tool_call.assert_not_called()
        tool_message = self.tool_messages(provider)[0]
        self.assertEqual(tool_call_id_of(tool_message), "call_add")
        self.assertEqual(content_text(content_of(tool_message)), declined_text("add_numbers"))

    def test_wrong_tool_call(self):
        """Test that an answer to a call that doesn't wait is refused."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(add))
        decision = PromptChatApiToolDecision(toolCallId="call_other", decision="allow")
        with self.assertRaises(SmarterValueError):
            provider.resume_tool_round(decision)

    def test_nothing_waits(self):
        """Test that an answer when nothing waits is refused."""
        provider = self.provider([system_message("You are a helpful assistant."), user_message("Hi.")])
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="allow")
        with self.assertRaises(SmarterValueError):
            provider.resume_tool_round(decision)
        provider.messages = []
        with self.assertRaises(SmarterValueError):
            provider.resume_tool_round(decision)

    def test_new_message_declines_every_call_that_waits(self):
        """Test that a new message instead of an answer declines every call that waits."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        echo = self.tool_call("call_echo", "echo", {"text": "hi"})
        provider = self.provider(self.paused_thread(add, echo))
        with capture_signal(llm_tool_confirmation_answered) as answers:
            provider.decline_pending_tool_calls()
        ids = [tool_call_id_of(message) for message in self.tool_messages(provider)]
        self.assertEqual(ids, ["call_add", "call_echo"])
        self.assertEqual([answer["decision"] for answer in answers], [DECLINED, DECLINED])
        self.assertEqual(pending_tool_calls(required(provider.messages, "provider.messages")), [])

    def test_continue_prompt(self):
        """Test that an answered round continues the prompt's tool rounds, counted since the user's message."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(add))
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="deny")
        with mock.patch.object(SmarterHarness, "run_tool_rounds") as run_tool_rounds:
            provider.continue_prompt(decision)
        run_tool_rounds.assert_called_once_with([], tool_rounds=1)

    def test_continue_prompt_pauses_again(self):
        """Test that the next call of the round that waits pauses the prompt again, without calling the LLM."""
        first = self.tool_call("call_first", "add_numbers", {"a": 2, "b": 3})
        second = self.tool_call("call_second", "add_numbers", {"a": 4, "b": 5})
        provider = self.provider(self.paused_thread(first, second))
        decision = PromptChatApiToolDecision(toolCallId="call_first", decision="deny")
        with (
            mock.patch.object(SmarterHarness, "run_tool_rounds") as run_tool_rounds,
            capture_signal(prompt_resumed) as resumed,
            capture_signal(prompt_paused) as pauses,
        ):
            provider.continue_prompt(decision)
        run_tool_rounds.assert_not_called()
        self.assertEqual([event["decision"] for event in resumed], ["deny"])
        self.assertEqual([event["waits_for"] for event in pauses], [WAITS_FOR_USER])
        self.assertEqual(required(provider.confirmation, "provider.confirmation").toolCallId, "call_second")
        response = provider.first_iteration[_InternalKeys.RESPONSE_KEY]
        self.assertEqual(response["id"], "confirmation_required")

    def test_requested_decision(self):
        """Test that the request's confirmation is read, and that an invalid one is refused."""
        provider = self.provider([])
        provider.data = {"messages": [], "confirmation": {"toolCallId": "call_add", "decision": "deny"}}
        decision = required(provider.requested_decision(), "decision")
        self.assertEqual(decision.decision, "deny")
        provider.data = {"messages": []}
        self.assertIsNone(provider.requested_decision())
        provider.data = {"messages": [], "confirmation": {"toolCallId": "call_add", "decision": "maybe"}}
        with self.assertRaises(SmarterValueError):
            provider.requested_decision()

    def arguments_guardrail(self, provider: SmarterHarness, action: str) -> Guardrail:
        """Give the provider an arguments Guardrail that matches the word secret, deleted when the test ends."""
        guardrail = Guardrail.objects.create(
            name=f"test_confirmations_arguments_{action}",
            user_profile=self.user_profile,
            description="An arguments guardrail for unit testing.",
            version="1.0.0",
            stage="arguments",
            strategy="keyword",
            config={"keywords": ["secret"]},
            action=action,
        )
        self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
        self.addCleanup(GuardrailEvent.objects.filter(guardrail_id=guardrail.pk).delete)
        provider.guardrail_pipeline = GuardrailPipeline([guardrail])
        return guardrail

    def test_a_blocked_call_never_waits(self):
        """Test that the user is never asked to allow a call that an arguments Guardrail blocks."""
        add = self.tool_call("call_add", "add_numbers", {"a": "the secret", "b": 3})
        echo = self.tool_call("call_echo", "echo", {"text": "hi"})
        provider = self.provider(self.paused_thread(add, echo))
        self.arguments_guardrail(provider, "block")
        with (
            mock_mcp_server(),
            mock.patch.object(SmarterHarness, "handle_tool_called"),
            capture_signal(llm_tool_confirmation_requested) as requested,
        ):
            answered = provider.answer_tool_calls([add, echo])
        self.assertTrue(answered)
        self.assertIsNone(provider.confirmation)
        self.assertEqual(requested, [])
        tool_messages = self.tool_messages(provider)
        self.assertEqual([tool_call_id_of(message) for message in tool_messages], ["call_add", "call_echo"])
        self.assertEqual(content_text(content_of(tool_messages[0])), BLOCKED_TOOL_CALL_PLACEHOLDER)
        self.assertEqual(content_text(content_of(tool_messages[1])), "hi")

    def test_a_redacted_call_waits_with_its_redacted_arguments(self):
        """Test that the user is asked to allow the redacted call, which the saved thread carries too."""
        add = self.tool_call("call_add", "add_numbers", {"a": "the secret", "b": 3})
        provider = self.provider(self.paused_thread(add))
        self.arguments_guardrail(provider, "redact")
        with mock_mcp_server():
            answered = provider.answer_tool_calls([add])
        self.assertFalse(answered)
        confirmation = required(provider.confirmation, "provider.confirmation")
        self.assertEqual(confirmation.arguments, {"a": "the [REDACTED]", "b": 3})
        pending = pending_tool_calls(required(provider.messages, "provider.messages"))
        waiting = ChatCompletionMessageToolCall.model_validate(pending[0])
        self.assertEqual(json.loads(waiting.function.arguments), {"a": "the [REDACTED]", "b": 3})

    def test_a_flagged_call_runs(self):
        """Test that an MCP call that an arguments Guardrail flags runs, and that its event is recorded."""
        echo = self.tool_call("call_echo", "echo", {"text": "a secret"})
        provider = self.provider(self.paused_thread(echo))
        guardrail = self.arguments_guardrail(provider, "flag")
        with mock_mcp_server(), mock.patch.object(SmarterHarness, "handle_tool_called"):
            self.assertTrue(provider.answer_tool_calls([echo]))
        self.assertEqual(content_text(content_of(self.tool_messages(provider)[0])), "a secret")
        self.assertEqual(GuardrailEvent.objects.get(guardrail=guardrail).stage, "arguments")

    def test_waits_for_user(self):
        """Test which functions wait: an MCP tool that requires confirmation, and nothing else."""
        provider = self.provider([])
        self.assertTrue(provider.waits_for_user(f"mcp{self.mcpclient.id}_add_numbers"))
        self.assertFalse(provider.waits_for_user(f"mcp{self.mcpclient.id}_echo"))
        self.assertFalse(provider.waits_for_user("smarter_plugin_0000000001"))
        provider.withdraw_toolkit(MCP)
        self.assertFalse(provider.waits_for_user(f"mcp{self.mcpclient.id}_add_numbers"))
