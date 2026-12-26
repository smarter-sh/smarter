"""
Test that a prompt stops before a tool call that an approver must allow, and that only the approver's decision runs it.

This tests :class:`~smarter.apps.backoffice.harness.base.approvals.ApprovalsMixin`
and its wiring into the confirmations and the lifecycle, with the test MCP server, without calling an LLM. The test
MCPClient requires an approver for ``add_numbers``; its ``echo`` runs at once. The account's admin is the approver.
"""

import secrets
from datetime import timedelta
from typing import Optional
from unittest import mock

from django.utils import timezone
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from pydantic import SecretStr

from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.harness.signals import (
    ANSWERED_BY_APPROVAL,
    prompt_answered_locally,
    prompt_paused,
)
from smarter.apps.backoffice.llmtool.approvals.approvers import (
    denied_text,
    no_approver_text,
)
from smarter.apps.backoffice.llmtool.approvals.context import (
    CANCELLED,
    EXPIRED,
    WAITS_FOR_APPROVER,
    ApprovalDecision,
    approval_decision_context,
)
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.plugin.tests.base_classes import capture_signal
from smarter.apps.backoffice.llmtool.tests.base_classes import (
    TestLLMToolQueuedTasksMixin,
)
from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.backoffice.llmtool.toolkit_loaders import MCP, toolkit_loader
from smarter.apps.backoffice.mcpclient.caching import invalidate_cached_catalog
from smarter.apps.backoffice.mcpclient.models import MCPClient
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


class TestPromptApprovals(MCPClientTestBase, TestLLMToolQueuedTasksMixin, TestPromptQueuedTasksMixin):
    """
    Test the stop before an MCP tool call that waits for an approver, and the decisions that end it.

    The prompt's tasks are patched for the whole class: unpatched, a worker inserted the thread's messages while
    tearDownClass deleted the prompt, which failed on their foreign key now and then.
    """

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name="test_mcpclient_approvals_llmclient",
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
        ToolCallApproval.objects.filter(prompt=cls.prompt).delete()
        cls.prompt.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        LLMClientMCPClients.objects.create(llmclient=self.llmclient, mcpclient=self.mcpclient)
        self.addCleanup(LLMClientMCPClients.objects.filter(llmclient=self.llmclient).delete)
        self.require_approval(["add_numbers"])
        self.addCleanup(self.require_approval, [])
        self.addCleanup(ToolCallApproval.objects.filter(prompt=self.prompt).delete)
        self.addCleanup(self.llmclient_approval, None)

    def require_approval(self, patterns: list[str]) -> None:
        """Set the test MCPClient's requireApproval patterns, without saving it, which would queue its refresh."""
        MCPClient.objects.filter(pk=self.mcpclient.pk).update(require_approval=patterns)
        self.mcpclient.refresh_from_db()
        invalidate_cached_catalog(self.mcpclient)

    def llmclient_approval(self, approval: Optional[dict]) -> None:
        """Set the test LLMClient's spec.config.approval."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(approval=approval)
        self.llmclient.refresh_from_db()
        self.prompt.llmclient = self.llmclient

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

    def paused_thread(self, *tool_calls: ChatCompletionMessageToolCall) -> list[SmarterThreadMessage]:
        """Return a thread whose last message is the LLM's request for the tool calls given, none of them answered."""
        request = reply_message(tool_calls=list(tool_calls))
        thread: list[SmarterThreadMessage] = [
            system_message("You are a helpful assistant."),
            user_message("Add 2 and 3, then repeat hi."),
            assistant_message_of(request),
        ]
        return thread

    def tool_messages(self, provider: SmarterHarness) -> list[SmarterThreadMessage]:
        """Return the provider's tool messages."""
        messages = required(provider.messages, "provider.messages")
        tool_messages = []
        for message in messages:
            if role_of(message) == OpenAIMessageKeys.TOOL_MESSAGE_KEY:
                tool_messages.append(message)
        return tool_messages

    def pending_row(self, tool_call_id: str = "call_add") -> ToolCallApproval:
        """Return a request for approval that waits, for the test prompt."""
        approval = ToolCallApproval.objects.create(
            prompt=self.prompt,
            account=self.account,
            tool_call_id=tool_call_id,
            function_name=f"mcp{self.mcpclient.id}_add_numbers",
            tool_name="add_numbers",
            resource_name=self.mcpclient.name,
            arguments={"a": 2, "b": 3},
            expires_at=timezone.now() + timedelta(hours=1),
        )
        approval.approvers.set([self.admin_user])
        return approval

    def test_who_must_agree(self):
        """Test that requireApproval makes a tool wait for an approver, and the LLMClient's tools add any tool."""
        provider = self.provider([])
        add = f"mcp{self.mcpclient.id}_add_numbers"
        echo = f"mcp{self.mcpclient.id}_echo"
        self.assertEqual(provider.tool_waits_for(add), ToolWait.APPROVER)
        self.assertEqual(provider.tool_waits_for(echo), ToolWait.NONE)
        self.assertFalse(provider.waits_for_user(add))
        self.llmclient_approval({"tools": ["echo"]})
        self.assertEqual(provider.tool_waits_for(echo), ToolWait.APPROVER)
        # a function that no resource offers never waits for an approver.
        self.assertEqual(provider.tool_waits_for("smarter_plugin_0000000001"), ToolWait.NONE)

    def test_stops_for_an_approver(self):
        """Test that the calls before one that waits are answered, and that the request is queued for the admin."""
        echo = self.tool_call("call_echo", "echo", {"text": "hi"})
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(echo, add))
        provider.prompt_cacheable = True
        provider.prompt_tokens, provider.completion_tokens, provider.total_tokens = 666, 23, 689
        with mock_mcp_server(), mock.patch.object(SmarterHarness, "handle_tool_called"):
            answered = provider.answer_tool_calls([echo, add])
        self.assertFalse(answered)
        self.assertEqual([tool_call_id_of(message) for message in self.tool_messages(provider)], ["call_echo"])
        confirmation = required(provider.confirmation, "provider.confirmation")
        self.assertEqual(confirmation.toolCallId, "call_add")
        self.assertEqual(confirmation.waitsFor, WAITS_FOR_APPROVER)
        self.assertIsNotNone(confirmation.expiresAt)
        self.assertEqual(confirmation.arguments, {"a": 2, "b": 3})
        self.assertFalse(provider.prompt_cacheable)
        queued = self.llmtool_calls("record_tool_call_approval")
        self.assertEqual(len(queued), 1)
        request = queued[0]["request"]
        self.assertEqual(request["tool_call_id"], "call_add")
        self.assertEqual(request["prompt_id"], self.prompt.pk)
        self.assertEqual(request["approver_ids"], [self.admin_user.pk])
        self.assertEqual(request["arguments"], {"a": 2, "b": 3})
        self.assertIsNone(request["end_user_id"])
        # the model call that chose the tool, whose tokens the tool's charge uses once it runs, in the worker.
        run_context = request["run_context"]
        self.assertEqual(run_context["prompt_tokens"], 666)
        self.assertEqual(run_context["completion_tokens"], 23)
        self.assertEqual(run_context["total_tokens"], 689)
        pending = pending_tool_calls(required(provider.messages, "provider.messages"))
        self.assertEqual([call["id"] for call in pending], ["call_add"])

    def test_nobody_may_approve(self):
        """Test that a call that nobody may approve doesn't wait: the LLM is told that it didn't run."""
        self.llmclient_approval({"approvers": ["nobody_by_this_name"]})
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(add))
        provider.prompt_cacheable = True
        with mock.patch.object(SmarterHarness, "process_tool_call") as process_tool_call:
            answered = provider.answer_tool_calls([add])
        self.assertTrue(answered)
        process_tool_call.assert_not_called()
        self.assertIsNone(provider.confirmation)
        # the answer depends on who may approve, so it is never cached.
        self.assertFalse(provider.prompt_cacheable)
        self.assertEqual(self.llmtool_calls("record_tool_call_approval"), [])
        tool_message = self.tool_messages(provider)[0]
        self.assertEqual(content_text(content_of(tool_message)), no_approver_text("add_numbers"))

    def test_the_user_cannot_allow_it(self):
        """Test that an allow outside the worker's decision is refused, so the call never runs on the user's word."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(add))
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="allow")
        with mock.patch.object(SmarterHarness, "process_tool_call") as process_tool_call:
            with self.assertRaises(SmarterValueError):
                provider.resume_tool_round(decision)
        process_tool_call.assert_not_called()

    def test_another_requests_decision_is_refused(self):
        """Test that a decision of another request can't answer the call that waits."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(add))
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="allow")
        other = ApprovalDecision(tool_call_id="call_other", status=ToolCallApproval.Status.APPROVED, reason="")
        with approval_decision_context(other), self.assertRaises(SmarterValueError):
            provider.resume_tool_round(decision)

    def test_the_approver_allows_it(self):
        """Test that the approver's allow runs the call with the arguments that they saw, then the rest of the round."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        echo = self.tool_call("call_echo", "echo", {"text": "hi"})
        provider = self.provider(self.paused_thread(add, echo))
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="allow")
        approved = ApprovalDecision(tool_call_id="call_add", status=ToolCallApproval.Status.APPROVED, reason="")
        with (
            approval_decision_context(approved),
            mock_mcp_server(),
            mock.patch.object(SmarterHarness, "handle_tool_called"),
        ):
            answered = provider.resume_tool_round(decision)
        self.assertTrue(answered)
        tool_messages = self.tool_messages(provider)
        self.assertEqual([tool_call_id_of(message) for message in tool_messages], ["call_add", "call_echo"])
        self.assertEqual(content_text(content_of(tool_messages[0])), "5")

    def test_the_allowed_call_is_charged_with_the_tokens_that_chose_it(self):
        """Test that the call that runs in the worker charges its MCPClient the tokens of the model call that chose it."""
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        provider = self.provider(self.paused_thread(add))
        # the worker's run charges whoever the request recorded, e.g. the person prompting in the workbench.
        provider.prompting_user_profile = self.user_profile
        decision = PromptChatApiToolDecision(toolCallId="call_add", decision="allow")
        approved = ApprovalDecision(
            tool_call_id="call_add",
            status=ToolCallApproval.Status.APPROVED,
            prompt_tokens=666,
            completion_tokens=23,
            total_tokens=689,
        )
        target = "smarter.apps.backoffice.harness.base.charges.queue_create_charge"
        with approval_decision_context(approved), mock_mcp_server(), mock.patch(target) as queue_create_charge:
            provider.first_iteration[_InternalKeys.REQUEST_KEY] = {}
            provider.first_iteration[_InternalKeys.RESPONSE_KEY] = {}
            provider.resume_tool_round(decision)
        charged = queue_create_charge.call_args_list
        self.assertEqual(len(charged), 1)
        self.assertEqual(charged[0].args[0], self.mcpclient.record_locator)
        self.assertEqual(charged[0].args[2:5], (666, 23, 689))

    def test_the_approver_denies_it(self):
        """Test that the LLM reads why the call didn't run: a denial with its note, a cancel or an expiry."""
        cases = [
            (ToolCallApproval.Status.DENIED, "too risky"),
            (ToolCallApproval.Status.DENIED, CANCELLED),
            (ToolCallApproval.Status.EXPIRED, EXPIRED),
        ]
        for status, reason in cases:
            with self.subTest(status=status, reason=reason):
                add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
                provider = self.provider(self.paused_thread(add))
                decision = PromptChatApiToolDecision(toolCallId="call_add", decision="deny")
                denied = ApprovalDecision(tool_call_id="call_add", status=status, reason=reason)
                with (
                    approval_decision_context(denied),
                    mock.patch.object(SmarterHarness, "process_tool_call") as process_tool_call,
                ):
                    provider.resume_tool_round(decision)
                process_tool_call.assert_not_called()
                text = content_text(content_of(self.tool_messages(provider)[0]))
                self.assertEqual(text, denied_text("add_numbers", denied))
        self.assertIn("too risky", denied_text("add_numbers", ApprovalDecision("x", "denied", "too risky")))

    def test_continue_prompt_stops_again_for_an_approver(self):
        """Test that the next call of the round that waits for an approver stops the prompt again, and says so."""
        first = self.tool_call("call_first", "echo", {"text": "hi"})
        second = self.tool_call("call_second", "add_numbers", {"a": 4, "b": 5})
        self.llmclient_approval({"tools": ["echo"]})
        provider = self.provider(self.paused_thread(first, second))
        decision = PromptChatApiToolDecision(toolCallId="call_first", decision="deny")
        denied = ApprovalDecision(tool_call_id="call_first", status=ToolCallApproval.Status.DENIED, reason="")
        with (
            approval_decision_context(denied),
            mock.patch.object(SmarterHarness, "run_tool_rounds") as rounds,
            capture_signal(prompt_paused) as pauses,
        ):
            provider.continue_prompt(decision)
        rounds.assert_not_called()
        self.assertEqual([pause["waits_for"] for pause in pauses], [WAITS_FOR_APPROVER])
        confirmation = required(provider.confirmation, "provider.confirmation")
        self.assertEqual(confirmation.toolCallId, "call_second")
        self.assertEqual(confirmation.waitsFor, WAITS_FOR_APPROVER)
        response = provider.first_iteration[_InternalKeys.RESPONSE_KEY]
        self.assertEqual(response["id"], "approval_required")

    def test_pending_approval(self):
        """Test that the session's request that waits is found, except by the worker that finishes it."""
        provider = self.provider([])
        self.assertIsNone(provider.pending_approval())
        approval = self.pending_row()
        self.assertEqual(provider.pending_approval(), approval)
        decision = ApprovalDecision(tool_call_id="call_add", status=ToolCallApproval.Status.APPROVED, reason="")
        with approval_decision_context(decision):
            self.assertIsNone(provider.pending_approval())
        ToolCallApproval.objects.filter(pk=approval.pk).update(status=ToolCallApproval.Status.APPROVED)
        self.assertIsNone(provider.pending_approval())

    def test_a_prompt_while_it_waits(self):
        """Test that a new message changes nothing, and is answered with the request that waits."""
        approval = self.pending_row()
        add = self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})
        thread = self.paused_thread(add)
        provider = self.provider(thread)
        with (
            mock.patch.object(SmarterHarness, "prepare_waiting_prompt"),
            capture_signal(prompt_answered_locally) as answers,
        ):
            provider.answer_while_approval_waits(approval, None)
        self.assertEqual([answer["answered_by"] for answer in answers], [ANSWERED_BY_APPROVAL])
        confirmation = required(provider.confirmation, "provider.confirmation")
        self.assertEqual(confirmation.toolCallId, "call_add")
        self.assertEqual(confirmation.waitsFor, WAITS_FOR_APPROVER)
        self.assertEqual(provider.first_iteration[_InternalKeys.RESPONSE_KEY]["id"], "approval_pending")
        self.assertEqual(provider.messages, thread)
        self.assertEqual(self.llmtool_calls("decide_tool_call_approval"), [])
        # an allow from the chat is answered the same way.
        allow = PromptChatApiToolDecision(toolCallId="call_add", decision="allow")
        with mock.patch.object(SmarterHarness, "prepare_waiting_prompt"):
            provider.answer_while_approval_waits(approval, allow)
        self.assertEqual(self.llmtool_calls("decide_tool_call_approval"), [])

    def test_a_deny_while_it_waits_cancels_it(self):
        """Test that the chat's deny of the call that waits queues its cancellation, a denial."""
        approval = self.pending_row()
        provider = self.provider(self.paused_thread(self.tool_call("call_add", "add_numbers", {"a": 2, "b": 3})))
        deny = PromptChatApiToolDecision(toolCallId="call_add", decision="deny")
        with mock.patch.object(SmarterHarness, "prepare_waiting_prompt"):
            provider.answer_while_approval_waits(approval, deny)
        self.assertEqual(provider.first_iteration[_InternalKeys.RESPONSE_KEY]["id"], "approval_cancelled")
        self.assertEqual(
            self.llmtool_calls("decide_tool_call_approval"),
            [
                {
                    "approval_id": approval.pk,
                    "status": ToolCallApproval.Status.DENIED,
                    "decided_by_id": None,
                    "reason": CANCELLED,
                }
            ],
        )
