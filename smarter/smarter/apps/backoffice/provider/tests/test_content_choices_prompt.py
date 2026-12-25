"""
Test that a prompt pauses when the LLM asks a question with options to pick from, and that the next prompt answers it.

This tests :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.content_choices.ContentChoicesMixin`,
without calling an LLM.
"""

import secrets
from typing import Optional
from unittest import mock

import httpx
import openai
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from pydantic import SecretStr

from smarter.apps.backoffice.guardrail.services import GuardrailBlockedError
from smarter.apps.backoffice.prompt.content_choices import (
    ASK_MULTIPLE_CHOICE,
    NOT_OFFERED_TEXT,
    OFFER_PAIR,
    ONE_QUESTION_TEXT,
    SKIPPED_TEXT,
    content_choices_context,
)
from smarter.apps.backoffice.prompt.contract.builders import prompt_result_v2
from smarter.apps.backoffice.prompt.contract.models import PromptChatApiToolDecision
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    Prompt,
)
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base import (
    completions as completions_module,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    BLOCKED_TOOL_CALL_PLACEHOLDER,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.content_choices import (
    NOTHING_WAITS,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai import (
    api as api_module,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    identified,
    is_new,
    marked,
    message_id_of,
    pending_tool_calls,
    role_of,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    assistant_message,
    assistant_message_of,
    content_text,
    reply,
    reply_message,
    system_message,
    user_message,
)
from smarter.lib.typing import SmarterDictType, required

PAIR = {
    "question": "Which one?",
    "options": [{"title": "Sea", "content": "Sun and sand."}, {"title": "Snow", "content": "Ice."}],
}
MULTIPLE_CHOICE = {"question": "Where?", "options": ["Rome", "Oslo"], "max_picks": 2, "allow_other": True}


class TestContentChoicesPrompt(TestAccountMixin, TestPromptQueuedTasksMixin):
    """Test the pause for a question, and the prompt that answers or skips it."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_questions_{self.hash_suffix}",
            user_profile=self.user_profile,
            feedback_buttons=True,
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)

    def provider(self, messages: list[SmarterThreadMessage], shown: bool = True) -> SmarterHarness:
        """A harness for the session, with the messages given, and the question tools offered if the chat shows them."""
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
        with content_choices_context(shown):
            provider.handle_content_choices()
        provider.serialized_tool_calls = []
        return provider

    def call(self, call_id: str, name: str, arguments: object) -> ChatCompletionMessageToolCall:
        """The LLM's call of a tool."""
        text = arguments if isinstance(arguments, str) else json.dumps(arguments)
        function = Function(name=name, arguments=text)
        return ChatCompletionMessageToolCall(id=call_id, type="function", function=function)

    def thread(self, *tool_calls: ChatCompletionMessageToolCall) -> list[SmarterThreadMessage]:
        """A thread whose last message makes the tool calls given."""
        request = identified(assistant_message_of(reply_message(tool_calls=list(tool_calls))))
        return [system_message("You plan holidays."), user_message("Help me."), request]

    def tool_texts(self, provider: SmarterHarness) -> list[str]:
        """The texts of the thread's tool messages."""
        messages = required(provider.messages, "messages")
        return [content_text(content_of(m)) for m in messages if role_of(m) == OpenAIMessageKeys.TOOL_MESSAGE_KEY]

    def ask(self, name: str = OFFER_PAIR, arguments: object = None) -> SmarterHarness:
        """A harness that paused for a question."""
        call = self.call("call_ask", name, arguments or PAIR)
        provider = self.provider(self.thread(call))
        self.assertFalse(provider.answer_tool_calls([call]))
        # the question is queued: save it, as the worker would.
        self.save_content_choices()
        return provider

    def prepare(
        self, thread: Optional[list[SmarterThreadMessage]], text: str, answer: Optional[SmarterDictType] = None, **mocks
    ) -> SmarterHarness:
        """Prepare the session's next prompt, whose stored thread is the one given."""
        provider = self.provider([])
        provider.data = {"messages": [user_message(text)]}  # type: ignore[assignment]
        if answer is not None:
            provider.data[_InternalKeys.SMARTER_CONTENT_CHOICE_ANSWER_KEY] = answer  # type: ignore[index,call-overload]
        with (
            mock.patch.object(SmarterHarness, "prepare_settings"),
            mock.patch.object(SmarterHarness, "prepare_tools"),
            mock.patch.object(SmarterHarness, "saved_thread", thread),
            mock.patch.object(SmarterHarness, "handle_input_guardrails", autospec=True, **mocks),
        ):
            provider.prepare_prompt()
        # the answer is queued: save it, as the worker would.
        self.save_content_choices()
        return provider

    def test_a_prompt_that_fails_early_returns_only_its_error(self):
        """
        A prompt that fails before its first request doesn't return the person's message (issue #1339).

        Smarter Chat displays the message when the person sends it, and would display a returned one again.
        """
        thread: list[SmarterThreadMessage] = [
            system_message("You plan holidays."),
            user_message("Help me."),
            assistant_message("Where to?"),
        ]
        provider = self.prepare(thread, "To the sea.")
        messages = required(provider.messages, "messages")
        self.assertEqual(content_text(content_of(messages[-1])), "To the sea.")

        # begin_prompt(), which these tests skip, sets the user that a prompt is charged to.
        provider.user_profile = self.user_profile
        provider.handle_prompt_exception(ValueError("the tools could not be read"))
        roles = [role_of(message) for message in provider.new_messages]
        self.assertIn(OpenAIMessageKeys.SMARTER_ERROR_KEY, roles)
        self.assertNotIn(OpenAIMessageKeys.USER_MESSAGE_KEY, roles)

    def test_offered_if_the_chat_shows_them(self):
        provider = self.provider([])
        self.assertEqual(provider.content_choice_tools, (ASK_MULTIPLE_CHOICE, OFFER_PAIR))
        self.assertEqual([tool["function"]["name"] for tool in provider.tools or []], [ASK_MULTIPLE_CHOICE, OFFER_PAIR])
        self.assertEqual(self.provider([], shown=False).content_choice_tools, ())

    def test_a_pair_needs_likes_or_dislikes(self):
        self.llmclient.feedback_buttons = False
        self.assertEqual(self.provider([]).content_choice_tools, (ASK_MULTIPLE_CHOICE,))
        self.llmclient.feedback_swipe = True
        self.assertEqual(self.provider([]).content_choice_tools, (ASK_MULTIPLE_CHOICE, OFFER_PAIR))

    def test_offered_if_the_model_can_ask(self):
        other_tools = [{"type": "function", "function": {"name": "get_weather"}}]
        for model, reasoning_effort, tools, expected in (
            ("gpt-4o-mini", None, None, True),
            ("gpt-5-search-api", None, None, False),
            ("gpt-6-luna", None, None, True),
            ("gpt-6-luna", "none", None, True),
            # its questions alone would stop it from reasoning as hard as the manifest says.
            ("gpt-6-luna", "high", None, False),
            ("gpt-5.4", "high", None, False),
            ("gpt-6-luna", "high", other_tools, True),
            ("gpt-5.2", "high", None, True),
        ):
            with self.subTest(model=model, reasoning_effort=reasoning_effort, tools=tools):
                provider = self.provider([])
                provider.model = model
                provider.reasoning_effort = reasoning_effort  # type: ignore[assignment]
                provider.tools = tools  # type: ignore[assignment]
                self.assertEqual(provider.model_can_ask(), expected)

    def test_pauses_and_saves_the_question(self):
        provider = self.ask()
        choice = required(provider.content_choice, "content_choice")
        row = ContentChoice.objects.get(prompt=self.prompt)
        self.assertEqual((row.kind, row.question, row.tool_call_id), ("pair", "Which one?", "call_ask"))
        self.assertEqual(row.options, PAIR["options"])
        message = required(provider.messages, "messages")[2]
        self.assertEqual(row.message_id, message_id_of(message))
        self.assertEqual(choice.smarter_message_id, row.message_id)
        self.assertFalse(provider.prompt_cacheable)
        self.assertEqual(self.tool_texts(provider), [])

    def test_the_response_carries_the_question(self):
        provider = self.ask(ASK_MULTIPLE_CHOICE, MULTIPLE_CHOICE)
        provider.first_iteration[_InternalKeys.RESPONSE_KEY] = {"id": "x", "choices": []}
        completion = provider.handle_completion()
        data, _, _ = prompt_result_v2({"statusCode": 200, "body": json.dumps(completion)})
        choice = data[_InternalKeys.SMARTER_CONTENT_CHOICE_KEY]
        self.assertEqual((choice["kind"], choice["max_picks"], choice["allow_other"]), ("multiple_choice", 2, True))
        self.assertEqual(choice["status"], "waiting")

    def test_asks_one_question_after_the_other_calls(self):
        """Test that a round's other calls are answered first, and that its second question isn't shown."""
        first = self.call("call_1", OFFER_PAIR, PAIR)
        second = self.call("call_2", ASK_MULTIPLE_CHOICE, MULTIPLE_CHOICE)
        other = self.call("call_3", "get_weather", {})
        provider = self.provider(self.thread(first, second, other))
        with mock.patch.object(SmarterHarness, "process_tool_call") as process_tool_call:
            self.assertFalse(provider.answer_tool_calls([first, second, other]))
        process_tool_call.assert_called_once_with(other)
        self.assertEqual(self.tool_texts(provider), [ONE_QUESTION_TEXT])
        self.assertEqual(required(provider.content_choice, "content_choice").kind, "pair")

    def test_tells_the_llm_about_a_question_that_it_cannot_ask(self):
        """Test that the LLM reads why its question wasn't shown, and that the prompt goes on."""
        calls = [
            self.call("call_1", OFFER_PAIR, {"question": "Which one?", "options": []}),
            self.call("call_2", ASK_MULTIPLE_CHOICE, "not json"),
        ]
        provider = self.provider(self.thread(*calls))
        self.assertTrue(provider.answer_tool_calls(list(calls)))
        invalid, not_json = self.tool_texts(provider)
        self.assertIn("options: List should have at least 2 items", invalid)
        self.assertIn("not JSON", not_json)
        self.assertIsNone(provider.content_choice)
        self.assertFalse(ContentChoice.objects.filter(prompt=self.prompt).exists())

    def test_a_question_that_was_not_offered(self):
        call = self.call("call_1", OFFER_PAIR, PAIR)
        provider = self.provider(self.thread(call), shown=False)
        self.assertTrue(provider.answer_tool_calls([call]))
        self.assertEqual(self.tool_texts(provider), [NOT_OFFERED_TEXT])

    def test_output_guardrails_redact_a_question(self):
        """Test that the person, and the saved question, have what the output guardrails let through."""
        redacted = reply(["Which one?", "Sea", "[redacted]", "Snow", "Ice."])
        with mock.patch.object(
            SmarterHarness, "handle_output_guardrails", return_value=redacted
        ) as handle_output_guardrails:
            provider = self.ask()
        screened = handle_output_guardrails.call_args.args[0]
        texts = [choice.message.content for choice in screened.choices]
        self.assertEqual(texts, ["Which one?", "Sea", "Sun and sand.", "Snow", "Ice."])
        choice = required(provider.content_choice, "content_choice")
        self.assertEqual(choice.options[0].content, "[redacted]")
        self.assertEqual(ContentChoice.objects.get(prompt=self.prompt).options[0]["content"], "[redacted]")

    def test_output_guardrails_block_a_question(self):
        blocked = reply(["No."])
        blocked.choices[0].finish_reason = "content_filter"
        call = self.call("call_1", OFFER_PAIR, PAIR)
        provider = self.provider(self.thread(call))
        with mock.patch.object(SmarterHarness, "handle_output_guardrails", return_value=blocked):
            self.assertTrue(provider.answer_tool_calls([call]))
        self.assertEqual(self.tool_texts(provider), [BLOCKED_TOOL_CALL_PLACEHOLDER])
        self.assertFalse(ContentChoice.objects.filter(prompt=self.prompt).exists())

    def answer(self, picks: list[int], other: str = "") -> SmarterDictType:
        """The request's answer to the session's question."""
        row = ContentChoice.objects.get(prompt=self.prompt)
        return {"smarter_message_id": row.message_id, "picks": picks, "other": other}

    def test_the_next_prompt_answers_the_question(self):
        thread = self.ask().messages
        provider = self.prepare(thread, "Snow", self.answer([2]))
        self.assertEqual(self.tool_texts(provider), ['The user prefers option 2 ("Snow").'])
        last = required(provider.messages, "messages")[-1]
        self.assertEqual((role_of(last), content_of(last)), (OpenAIMessageKeys.USER_MESSAGE_KEY, "Snow"))
        self.assertEqual(ContentChoiceAnswer.objects.get(content_choice__prompt=self.prompt).picks, [2])

    def test_an_answer_of_their_own(self):
        thread = self.ask(ASK_MULTIPLE_CHOICE, MULTIPLE_CHOICE).messages
        self.prepare(thread, "Rome, Paris", self.answer([1], "Paris"))
        saved = ContentChoiceAnswer.objects.get(content_choice__prompt=self.prompt)
        self.assertEqual((saved.picks, saved.other), ([1], "Paris"))

    def test_input_guardrails_redact_an_answer_of_their_own(self):
        """Test that what a guardrail redacted from the message isn't saved with the answer either."""

        def redact(provider: SmarterHarness) -> None:
            provider.input_text = "Rome, [redacted]"

        thread = self.ask(ASK_MULTIPLE_CHOICE, MULTIPLE_CHOICE).messages
        self.prepare(thread, "Rome, me@example.com", self.answer([1], "me@example.com"), side_effect=redact)
        saved = ContentChoiceAnswer.objects.get(content_choice__prompt=self.prompt)
        self.assertEqual(saved.other, "Rome, [redacted]")

    def test_input_guardrails_block_an_answer(self):
        thread = self.ask(ASK_MULTIPLE_CHOICE, MULTIPLE_CHOICE).messages
        with self.assertRaises(GuardrailBlockedError):
            self.prepare(thread, "Paris", self.answer([], "Paris"), side_effect=GuardrailBlockedError("No.", None))
        self.assertFalse(ContentChoiceAnswer.objects.filter(content_choice__prompt=self.prompt).exists())

    def test_another_message_skips_the_question(self):
        thread = self.ask().messages
        provider = self.prepare(thread, "Never mind.")
        self.assertEqual(self.tool_texts(provider), [SKIPPED_TEXT])
        self.assertEqual(pending_tool_calls(required(provider.messages, "messages")), [])
        self.assertFalse(ContentChoiceAnswer.objects.filter(content_choice__prompt=self.prompt).exists())

    def test_answers_that_are_refused(self):
        thread = self.ask(ASK_MULTIPLE_CHOICE, MULTIPLE_CHOICE).messages
        answered = [*required(thread, "thread"), user_message("Rome")]
        for stored, text, answer, error in (
            (thread, "Rome", {"picks": [1]}, "must have a smarter_message_id"),
            (thread, "Rome", {"smarter_message_id": "other", "picks": [1]}, NOTHING_WAITS),
            (answered, "Rome", self.answer([1]), NOTHING_WAITS),
            (None, "Rome", self.answer([1]), NOTHING_WAITS),
            (thread, "Rome", self.answer([7]), "no option 7"),
            (thread, "Rome", self.answer([], "Paris"), "must contain the answer"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(SmarterValueError, error):
                self.prepare(stored, text, answer)
        self.assertFalse(ContentChoiceAnswer.objects.filter(content_choice__prompt=self.prompt).exists())

    def test_the_stored_thread_is_not_new(self):
        """Test that a prompt that fails early doesn't return the last prompt's messages again."""
        provider = self.provider([])
        stored = [marked(user_message("hello"), True)]
        with mock.patch.object(SmarterHarness, "saved_thread", stored):
            thread = provider.stored_thread()
        self.assertFalse(is_new(thread[0]))

    def test_a_question_does_not_take_a_confirmation(self):
        thread = self.ask().messages
        provider = self.provider(required(thread, "thread"))
        with self.assertRaises(SmarterValueError):
            provider.resume_tool_round(PromptChatApiToolDecision(toolCallId="call_ask", decision="allow"))

    def test_a_question_after_a_confirmation(self):
        """Test that the question of a round whose other call waited for the user is asked once that is answered."""
        ask = self.call("call_ask", OFFER_PAIR, PAIR)
        waits = self.call("call_waits", "delete_file", {})
        provider = self.provider(self.thread(ask, waits))
        decision = PromptChatApiToolDecision(toolCallId="call_waits", decision="deny")
        provider.continue_prompt(decision)
        self.assertEqual(required(provider.content_choice, "content_choice").kind, "pair")
        response = required(provider.first_response, "first_response")
        self.assertEqual(response.id, "answer_required")

    def test_a_confirmed_prompt_has_its_guardrails(self):
        """Test that a prompt that continues after a confirmation loads the LLMClient's guardrails."""
        provider = self.provider([])
        with (
            mock.patch.object(SmarterHarness, "prepare_settings"),
            mock.patch.object(SmarterHarness, "prepare_tools"),
            mock.patch.object(SmarterHarness, "saved_thread", [user_message("hello")]),
            mock.patch.object(SmarterHarness, "load_guardrails") as load_guardrails,
        ):
            provider.prepare_resumed_prompt()
        load_guardrails.assert_called_once_with()

    def test_the_cache_tells_the_clients_apart(self):
        """Test that an answer for a chat that can't show questions isn't cached for one that can."""
        keys = []
        for shown in (True, False):
            provider = self.provider([user_message("hello")])
            provider.input_text = "hello"
            with (
                content_choices_context(shown),
                mock.patch(
                    "smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.caching."
                    "claim_first_message",
                    return_value=True,
                ),
            ):
                keys.append(required(provider.first_message_cache_key(), "key"))
        self.assertTrue(keys[0].content_choices)
        self.assertFalse(keys[1].content_choices)

    def rejected(self) -> openai.BadRequestError:
        """The error of a self-hosted model whose server takes no tools."""
        request = httpx.Request("POST", "https://llm.example.com/v1/chat/completions")
        body = {"message": "auto tool choice requires --enable-auto-tool-choice", "param": None}
        return openai.BadRequestError("rejected", response=httpx.Response(400, request=request), body=body)

    def test_a_model_that_rejects_the_question_tools_still_answers(self):
        model = "example-model"
        provider = self.provider([user_message("hi")])
        provider.model = model
        unsupported: set[str] = set()
        with (
            mock.patch.object(completions_module, "TOOLS_UNSUPPORTED_MODELS", unsupported),
            mock.patch.object(SmarterHarness, "append_message") as append_message,
            mock.patch.object(api_module.openai.chat.completions, "create") as create,
        ):
            create.side_effect = [self.rejected(), reply(["Hello."])]
            response = provider.create_first_completion({"model": model, "messages": [], "tools": provider.tools})
        self.assertEqual(response.choices[0].message.content, "Hello.")
        self.assertNotIn("tools", create.call_args.kwargs)
        self.assertEqual(unsupported, {model})
        # the owner of the LLMClient didn't ask for the tools, so there is nothing to warn about.
        append_message.assert_not_called()

    def test_an_error_that_is_not_about_the_question_tools_is_raised(self):
        unsupported: set[str] = set()
        provider = self.provider([user_message("hi")])
        provider.model = "example-model"
        kwargs = {"model": "example-model", "messages": [], "tools": provider.tools}
        with (
            mock.patch.object(completions_module, "TOOLS_UNSUPPORTED_MODELS", unsupported),
            mock.patch.object(api_module.openai.chat.completions, "create", side_effect=self.rejected()),
            self.assertRaises(openai.BadRequestError),
        ):
            provider.create_first_completion(kwargs)
        self.assertEqual(unsupported, set())

    def test_an_llmclients_own_tools_are_never_dropped(self):
        provider = self.provider([user_message("hi")])
        provider.model = "example-model"
        own_tool = {"type": "function", "function": {"name": "get_weather"}}
        kwargs = {"model": "example-model", "messages": [], "tools": [own_tool, *(provider.tools or [])]}
        with mock.patch.object(api_module.openai.chat.completions, "create", side_effect=self.rejected()):
            with self.assertRaises(openai.BadRequestError):
                provider.create_first_completion(kwargs)

    def test_no_warning_about_the_question_tools(self):
        provider = self.provider([])
        with mock.patch.object(SmarterHarness, "append_model_warning") as warning:
            provider.append_message_tools_unsupported(provider.tools or [])  # type: ignore[arg-type]
        warning.assert_not_called()
