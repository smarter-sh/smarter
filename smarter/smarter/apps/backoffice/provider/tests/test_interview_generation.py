"""
Test that the LLM fills in the steps of an Interview that have ``generate``, when the person reaches them.

This tests :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_generation.InterviewGenerationMixin`,
with a fake of the LLM, whose responses are each test's tool calls.
"""

from contextlib import ExitStack
from typing import Optional
from unittest import mock

import httpx
import openai
from openai.types.chat.chat_completion import ChatCompletion, Choice
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from openai.types.completion_usage import CompletionUsage
from pydantic import ValidationError

from smarter.apps.backoffice.prompt.content_choices import OFFER_PAIR
from smarter.apps.backoffice.prompt.contract.models import PromptChatApiContentChoice
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness import (
    OpenAICompatibleHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness import (
    completions as completions_module,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness import (
    interview_generation as generation_module,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_generation import (
    FILLED_TEXT,
    REFUSED_TOOL_TEXT,
    StepGenerationError,
    failure_reason,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
    tool_result_message,
)
from smarter.apps.backoffice.provider.tests.test_extension_prompt_integration import (
    SettingsWithMaxToolRounds,
)
from smarter.apps.backoffice.provider.tests.test_interviews_prompt import (
    InterviewPromptTestBase,
)
from smarter.apps.frontoffice.interview.llm.generation import FILL_STEP, FilledOptions
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, reply, reply_message
from smarter.lib.typing import SmarterDictType, required

LOOKUP = "lookup_courses"
"""The fake tool of the LLMClient, which the LLM calls to look the courses up."""

LOOKUP_TOOL = {"type": "function", "function": {"name": LOOKUP, "parameters": {"type": "object"}}}

COURSES = ["**SQL 101**: 4 weeks, free.", "**AI 101**: 6 weeks, free."]

TOKENS = 10
"""The total tokens of each of the fake LLM's responses."""


def call(name: str, arguments: object, call_id: str = "") -> ChatCompletionMessageToolCall:
    """The LLM's call of a tool."""
    function = Function(name=name, arguments=json.dumps(arguments))
    return ChatCompletionMessageToolCall(id=call_id or f"call_{name}", type="function", function=function)


def calls(*tool_calls: ChatCompletionMessageToolCall) -> ChatCompletion:
    """The LLM's response that makes the tool calls given."""
    message = reply_message(tool_calls=list(tool_calls))
    choice = Choice(index=0, finish_reason="tool_calls", message=message)
    usage = CompletionUsage(prompt_tokens=TOKENS - 2, completion_tokens=2, total_tokens=TOKENS)
    return ChatCompletion(
        id="test", object="chat.completion", created=0, model="gpt-6-luna", choices=[choice], usage=usage
    )


def fills(arguments: object) -> ChatCompletion:
    """The LLM's response that fills in the step."""
    return calls(call(FILL_STEP, arguments))


def offer_lookup(provider: OpenAICompatibleHarness, input_text: str) -> None:
    """A stand-in for offer_resource_tools, which offers the LLMClient's one tool."""
    provider.tools = [LOOKUP_TOOL]
    provider.available_functions[LOOKUP] = mock.Mock()


def run_lookup(provider: OpenAICompatibleHarness, tool_call: ChatCompletionMessageToolCall) -> None:
    """A stand-in for process_tool_call, which answers the lookup with the courses."""
    # the real one charges the tool the tokens of the response that called it, which must be known by now.
    assert provider.total_tokens == TOKENS, "a tool call has no tokens to be charged"
    # and it records the call in this list.
    assert isinstance(provider.serialized_tool_calls, list), "a tool call has nowhere to be recorded"
    provider.append_message(tool_result_message("; ".join(COURSES), tool_call.id, tool_call.function.name))


class TestInterviewGeneration(InterviewPromptTestBase):
    """Test the steps that the LLM fills in, and what happens when it fails to."""

    def setUp(self):
        super().setUp()
        self.generated = self.saved("generated.yaml")
        self.llmclient.interview = self.generated
        self.llmclient.save()
        # cleanups run last first: this one lets the LLMClient go of the Interview before the Interview is deleted.
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).update, interview=self.survey)

    def provider(self) -> OpenAICompatibleHarness:
        """A harness for the session, without the list of tool calls that a prompt's own tool rounds start."""
        provider = super().provider()
        provider.serialized_tool_calls = None
        return provider

    def faked(self, *responses: object, max_tool_rounds: Optional[int] = None) -> ExitStack:
        """The fakes of the LLM, which returns the responses given in order, and of the LLMClient's tool."""
        stack = ExitStack()
        self.offer = stack.enter_context(
            mock.patch.object(OpenAICompatibleHarness, "offer_resource_tools", autospec=True, side_effect=offer_lookup)
        )
        stack.enter_context(
            mock.patch.object(OpenAICompatibleHarness, "process_tool_call", autospec=True, side_effect=run_lookup)
        )
        self.create = stack.enter_context(
            mock.patch.object(completions_module.openai.chat.completions, "create", side_effect=list(responses))
        )
        if max_tool_rounds is not None:
            settings = SettingsWithMaxToolRounds(max_tool_rounds)
            stack.enter_context(mock.patch.object(generation_module, "smarter_settings", settings))
        return stack

    def request(self, number: int) -> SmarterDictType:
        """The keyword arguments of one of the requests to the LLM, counted from 0."""
        kwargs = dict(self.create.call_args_list[number].kwargs)
        return kwargs

    def tool_texts(self) -> list[str]:
        """The texts of the thread's tool messages."""
        texts = []
        for message in self.thread:
            if role_of(message) == OpenAIMessageKeys.TOOL_MESSAGE_KEY:
                texts.append(content_text(content_of(message)))
        return texts

    def row(self, step: str) -> ContentChoice:
        """The question that showed a step."""
        return ContentChoice.objects.get(prompt=self.prompt, step=step)

    def test_a_survey_that_the_llm_fills_in(self):
        with self.faked(calls(call(LOOKUP, {"level": "intro"})), fills({"options": COURSES})):
            _, turn = self.send("Hello")
        self.assertEqual(self.reply_text(turn), "Which course suits you better?")
        pick_course = self.row("pick_course")
        self.assertEqual([option["content"] for option in pick_course.options], COURSES)
        self.assertEqual(pick_course.kind, "pair")
        # the LLM may call the LLMClient's tools, until the last round requires it to fill the step in.
        first = self.request(0)
        tool_names = [tool["function"]["name"] for tool in first[_InternalKeys.TOOLS_KEY]]
        self.assertEqual(tool_names, [LOOKUP, FILL_STEP])
        self.assertEqual(first[_InternalKeys.TOOL_CHOICE], "required")
        self.assertIn("Look up two introductory courses", str(first[_InternalKeys.MESSAGES_KEY][-1]))
        # the tool's result is in the second request, and in the thread, with the answer to the fill-in call.
        self.assertIn(COURSES[0], str(self.request(1)[_InternalKeys.MESSAGES_KEY]))
        self.assertEqual(self.tool_texts(), ["; ".join(COURSES), FILLED_TEXT])
        # the reply is charged with the tokens of both requests.
        self.assertEqual(required(required(turn, "turn").response.usage, "usage").total_tokens, 2 * TOKENS)
        self.assertIn(
            f"The LLM filled in step pick_course ({2 * TOKENS} tokens), after calling {LOOKUP}.", self.notes()
        )

        with self.faked(fills({"options": ["Go", "Rust"]})):
            _, turn = self.send("Option 1", picks=[1])
        self.assertEqual(self.reply_text(turn), "What would you like to learn next?")
        self.assertIn("Smarter saved the answer to step pick_course: option 1.", self.notes())
        # the LLM that fills in the next step reads which course the person preferred, in words.
        next_request = str(self.request(0)[_InternalKeys.MESSAGES_KEY])
        self.assertIn(f"Option 1: {COURSES[0]}", next_request)
        self.assertIn("The user prefers option 1.", next_request)
        self.assertEqual(self.row("topics").max_picks, 2)

        with self.faked(fills({"text": "Thank you. Enjoy **SQL 101**."})):
            _, turn = self.send("Rust", picks=[2])
        # the answer is read against the options that the LLM filled in, not the step's own.
        self.assertIn("Smarter saved the answer to step topics: Rust.", self.notes())
        self.assertEqual(self.reply_text(turn), "Thank you. Enjoy **SQL 101**.")
        self.assertEqual(self.row("closing").question, "Thank you. Enjoy **SQL 101**.")

        _, turn = self.send("Continue", picks=[])
        self.assertEqual(self.session_run().status, "finished")

    def test_a_rule_that_names_neither(self):
        with self.faked(fills({"options": COURSES})):
            self.send("Hello")
        self.send("Neither", picks=[])
        self.assertEqual(self.session_run().status, "finished")

    def test_a_step_without_options_of_its_own_is_skipped(self):
        # three options don't fill in a pair.
        with self.faked(fills({"options": ["One", "Two", "Three"]}), fills({"options": ["Go", "Rust"]})):
            _, turn = self.send("Hello")
        self.assertEqual(self.reply_text(turn), "What would you like to learn next?")
        self.assertFalse(ContentChoice.objects.filter(prompt=self.prompt, step="pick_course").exists())
        # the prompt filled in two steps, and offered the LLMClient's tools once.
        self.assertEqual(self.offer.call_count, 1)
        self.assertEqual(len(self.request(1)[_InternalKeys.TOOLS_KEY]), 2)
        notes = self.notes()
        failed = [note for note in notes if note.startswith("The LLM failed to fill in step pick_course")]
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0].endswith("Smarter skips the step."))
        self.assertIn(
            "No rule of step pick_course matches the answer, so step topics follows, the next one in the list.", notes
        )

    def test_a_step_shows_its_own_options_if_the_llm_fails(self):
        error = openai.APIConnectionError(request=httpx.Request("POST", "https://api.example.com/v1/"))
        with self.faked(fills({"options": COURSES}), error):
            self.send("Hello")
            self.send("Option 2", picks=[2])
        self.assertEqual([option["title"] for option in self.row("topics").options], ["Python", "Databases"])
        self.assertEqual(
            self.notes()[-2],
            "The LLM failed to fill in step topics: the LLM provider failed (APIConnectionError). "
            "Smarter shows the step as its manifest declares it.",
        )
        with self.faked(reply(["Here are some topics."])):
            _, turn = self.send("Python", picks=[1])
        # an answer that fills nothing in is a failure too, and a content step shows its own text.
        self.assertEqual(self.reply_text(turn), "Thank you.")
        self.assertIn("the LLM answered without filling in the step", self.notes()[-2])

    def test_the_last_round_requires_the_fill_in_tool(self):
        lookup = calls(call(LOOKUP, {}))
        with self.faked(lookup, lookup, fills({"options": ["Go", "Rust"]}), max_tool_rounds=2):
            self.send("Hello")
        self.assertEqual(self.request(0)[_InternalKeys.TOOL_CHOICE], "required")
        named = {"type": "function", "function": {"name": FILL_STEP}}
        self.assertEqual(self.request(1)[_InternalKeys.TOOL_CHOICE], named)
        self.assertIn("the LLM didn't fill in the step", " ".join(self.notes()))
        # every tool call has its answer, so that the thread is one that the LLM accepts.
        self.assertEqual(self.tool_texts(), ["; ".join(COURSES), "; ".join(COURSES), FILLED_TEXT])

    def test_tools_that_wait_for_the_user_are_refused(self):
        refused = calls(
            call(OFFER_PAIR, {"question": "Which?"}, "call_question"),
            call("not_offered", {}, "call_unknown"),
            call(LOOKUP, {}, "call_mcp"),
        )
        with (
            self.faked(refused, fills({"options": COURSES})),
            mock.patch.object(OpenAICompatibleHarness, "waits_for_user", return_value=True),
        ):
            self.send("Hello")
        self.assertEqual(self.tool_texts(), [REFUSED_TOOL_TEXT, REFUSED_TOOL_TEXT, REFUSED_TOOL_TEXT, FILLED_TEXT])
        self.assertIn("The LLM filled in step pick_course", " ".join(self.notes()))
        self.assertNotIn("after calling", " ".join(self.notes()))

    def test_a_guardrail_blocks_a_tool_call(self):
        with (
            self.faked(calls(call(LOOKUP, {"q": "secret"})), fills({"options": COURSES})),
            mock.patch.object(OpenAICompatibleHarness, "handle_arguments_guardrails", return_value=None),
        ):
            self.send("Hello")
        self.assertEqual(len(self.tool_texts()), 2)
        self.assertEqual(self.row("pick_course").options[0]["content"], COURSES[0])

    def test_the_output_guardrails_screen_what_the_llm_filled_in(self):
        def redacted(provider: OpenAICompatibleHarness, choice: PromptChatApiContentChoice):
            options = []
            for option in choice.options:
                options.append(option.model_copy(update={"content": "[redacted]"}))
            return choice.model_copy(update={"options": options})

        with (
            self.faked(fills({"options": COURSES})),
            mock.patch.object(OpenAICompatibleHarness, "screen_question", autospec=True, side_effect=redacted),
        ):
            self.send("Hello")
        self.assertEqual([option["content"] for option in self.row("pick_course").options], ["[redacted]"] * 2)

        self.prompt = self.new_prompt()
        self.thread = []
        with (
            self.faked(fills({"options": COURSES}), fills({"options": ["Go", "Rust"]})),
            mock.patch.object(OpenAICompatibleHarness, "screen_question", return_value=None),
        ):
            _, turn = self.send("Hello")
        # a blocked pair has no options of its own, so it is skipped.
        self.assertEqual(self.reply_text(turn), "What would you like to learn next?")
        self.assertIn("a Guardrail blocked what the LLM filled in", " ".join(self.notes()))

    def test_failure_reasons(self):
        self.assertEqual(
            failure_reason(StepGenerationError("the LLM didn't fill in the step.")), "the LLM didn't fill in the step."
        )
        reason = failure_reason(SAMValidationError("a pair has exactly 2 options."))
        self.assertTrue(reason.startswith("what it filled in doesn't fit the step: "))
        self.assertIn("a pair has exactly 2 options.", reason)
        try:
            FilledOptions.model_validate({})
        except ValidationError as error:
            self.assertEqual(failure_reason(error), "what it filled in doesn't have the shape that the step needs.")
        self.assertEqual(failure_reason(KeyError("options")), "KeyError.")
