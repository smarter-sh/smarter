"""
Test the signals that the harness sends while a prompt runs, and their order.

Each prompt runs through :meth:`~smarter.apps.backoffice.harness.harness.SmarterHarness.harness` with an LLM whose
responses are faked, so the signals are those that a receiver of a real prompt gets. The signals of a prompt that
pauses for the person or an approver are tested with the tools that pause it, in the MCPClient app.
"""

from contextlib import ExitStack
from unittest import mock

from django.dispatch import Signal
from openai.types.chat.chat_completion_message_custom_tool_call import (
    ChatCompletionMessageCustomToolCall,
    Custom,
)

from smarter.apps.backoffice.guardrail.services import GuardrailBlockedError
from smarter.apps.backoffice.harness import signals
from smarter.apps.backoffice.harness.harness import SmarterHarness
from smarter.apps.backoffice.harness.lifecycle.llm_requests import called_function
from smarter.apps.backoffice.harness.prompt_cache import PromptCacheHit
from smarter.apps.backoffice.prompt.contract.models import PromptChatApiContentChoice
from smarter.apps.core.account.models import SmarterBudgetExceededError
from smarter.apps.frontoffice.llmclient.models import LLMClientExtensions
from smarter.lib.typing import SmarterDictType

from .base_classes import CREATE_PATCH, ExtensionPromptTestBase, completion

#: The signals whose order is tested, by name.
FOLLOWED = (
    "prompt_started",
    "prompt_prepared",
    "chat_request",
    "chat_response",
    "llm_tool_round_started",
    "llm_tool_requested",
    "llm_tool_responded",
    "llm_tool_round_finished",
    "prompt_answered_locally",
    "chat_response_failure",
    "prompt_finished",
)


class PromptSignals:
    """Record the followed signals, in the order in which they are sent, with their arguments."""

    def __init__(self):
        self.names: list[str] = []
        self.arguments: dict[str, SmarterDictType] = {}
        self.receivers = {}

    def __enter__(self) -> "PromptSignals":
        for name in FOLLOWED:
            signal: Signal = getattr(signals, name)
            receiver = self.recorder(name)
            # a signal keeps a weak reference to its receiver, so this object keeps the real one.
            self.receivers[name] = receiver
            signal.connect(receiver)
        return self

    def __exit__(self, *_):
        for name, receiver in self.receivers.items():
            getattr(signals, name).disconnect(receiver)

    def recorder(self, name: str):
        """Return a receiver that records the signal of this name."""

        def record(sender, **kwargs):
            self.names.append(name)
            self.arguments[name] = kwargs

        return record


class TestHarnessSignals(ExtensionPromptTestBase):
    """Test the signals of a prompt that the LLM answers, with and without tools, and of one that it doesn't."""

    def run_prompt(self, text: str, responses: list) -> PromptSignals:
        """Run a prompt whose LLM gives these responses, and return the signals that it sent."""
        with mock.patch(CREATE_PATCH, side_effect=responses), PromptSignals() as sent:
            self.provider().harness(self.user_profile, self.prompt, self.data(text))
        return sent

    def test_a_prompt_that_the_llm_answers(self):
        sent = self.run_prompt("Hi.", [completion("Hello.")])
        self.assertEqual(
            sent.names, ["prompt_started", "prompt_prepared", "chat_request", "chat_response", "prompt_finished"]
        )
        prepared = sent.arguments["prompt_prepared"]
        self.assertEqual(prepared["prompt"], self.prompt)
        self.assertFalse(prepared["is_resumed"])
        self.assertNotIn("ext_echo_echo", prepared["function_names"])

    def test_a_prompt_with_a_tool_round(self):
        extension = self.enable_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        sent = self.run_prompt("Echo.", [completion(tool_calls=[self.echo_call(1)]), completion("done")])
        expected = [
            "prompt_started",
            "prompt_prepared",
            "chat_request",
            "chat_response",
            "llm_tool_round_started",
            "llm_tool_requested",
            "llm_tool_responded",
            "llm_tool_round_finished",
            "chat_request",
            "chat_response",
            "prompt_finished",
        ]
        self.assertEqual(sent.names, expected)
        self.assertIn("ext_echo_echo", sent.arguments["prompt_prepared"]["function_names"])
        started = sent.arguments["llm_tool_round_started"]
        self.assertEqual(started["tool_round"], 1)
        self.assertEqual(started["function_names"], ["ext_echo_echo"])
        self.assertEqual(sent.arguments["llm_tool_round_finished"]["tool_round"], 1)

    def test_tool_rounds_are_numbered(self):
        extension = self.enable_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        calls = [completion(tool_calls=[self.echo_call(n)]) for n in range(2)]
        sent = self.run_prompt("Echo twice.", [*calls, completion("done")])
        self.assertEqual(sent.names.count("llm_tool_round_started"), 2)
        self.assertEqual(sent.names.count("llm_tool_round_finished"), 2)
        self.assertEqual(sent.arguments["llm_tool_round_finished"]["tool_round"], 2)

    def test_a_prompt_that_smarter_answers(self):
        """A guardrail, a budget or the cache answers: the LLM is not asked, and the signal says what answered."""
        cases = (
            ("handle_input_guardrails", GuardrailBlockedError("No.", None), signals.ANSWERED_BY_GUARDRAIL),
            ("authorize_budgets", SmarterBudgetExceededError("Used up."), signals.ANSWERED_BY_BUDGET),
            ("handle_prompt_cache_lookup", PromptCacheHit(completion("Hello.")), signals.ANSWERED_BY_CACHE),
        )
        for step, error, answered_by in cases:
            with self.subTest(answered_by=answered_by), mock.patch.object(SmarterHarness, step, side_effect=error):
                sent = self.run_prompt("Hi.", [])
                self.assertEqual(sent.arguments["prompt_answered_locally"]["answered_by"], answered_by)
                self.assertNotIn("chat_request", sent.names)
                self.assertNotIn("prompt_prepared", sent.names)
                self.assertEqual(sent.names[-1], "prompt_finished")

    def test_a_prompt_that_fails(self):
        sent = self.run_prompt("Hi.", [RuntimeError("a bug")])
        self.assertIn("chat_response_failure", sent.names)
        self.assertNotIn("prompt_answered_locally", sent.names)
        self.assertEqual(sent.names[-1], "prompt_finished")

    def test_what_a_paused_prompt_waits_for(self):
        """A question that the LLM asked waits for an answer.

        A tool call waits for the person, or for an approver.
        """
        provider = self.provider()
        approver = mock.MagicMock(waitsFor=signals.WAITS_FOR_APPROVER)
        user = mock.MagicMock(waitsFor="user")
        question = mock.MagicMock(spec=PromptChatApiContentChoice)
        cases = (
            (question, None, signals.WAITS_FOR_ANSWER),
            (None, approver, signals.WAITS_FOR_APPROVER),
            (None, user, signals.WAITS_FOR_USER),
        )
        for content_choice, confirmation, expected in cases:
            with self.subTest(expected=expected), ExitStack() as patches:
                patches.enter_context(mock.patch.object(provider, "content_choice", content_choice))
                patches.enter_context(mock.patch.object(provider, "confirmation", confirmation))
                self.assertEqual(provider.waits_for(), expected)

    def test_the_name_of_a_custom_tool_call(self):
        custom = ChatCompletionMessageCustomToolCall(
            id="call_1", type="custom", custom=Custom(name="run_code", input="1 + 1")
        )
        self.assertEqual(called_function(custom), "run_code")
        self.assertEqual(called_function(self.echo_call(1)), "ext_echo_echo")
