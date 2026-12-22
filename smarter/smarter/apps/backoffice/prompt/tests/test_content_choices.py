"""Test the rules of the LLM's questions that have options to pick from."""

import secrets
from typing import Optional
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, override_settings
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)

from smarter.apps.backoffice.prompt.content_choices import (
    ASK_MULTIPLE_CHOICE,
    OFFER_PAIR,
    MultipleChoiceArguments,
    PairArguments,
    answer_text,
    check_answer,
    content_choice_from_model,
    content_choice_of,
    content_choices_context,
    content_choices_shown,
    multiple_choice_tool,
    pair_tool,
)
from smarter.apps.backoffice.prompt.contract.builders import displays_content_choices
from smarter.apps.backoffice.prompt.contract.models import (
    MAX_CONTENT_CHOICE_OPTIONS,
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    Prompt,
    PromptHistory,
)
from smarter.apps.backoffice.prompt.views.detailviews import PromptConfigView
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.openai.messages import (
    assistant_message_of,
    reply_message,
    user_message,
)
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

CONFIG_VIEW = "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view"

PAIR = {"question": "Which one?", "options": [{"title": "Sea", "content": "# Sea"}, {"title": "Snow", "content": "x"}]}


class TestContentChoiceTools(SmarterTestBase):
    """Test the tools with which the LLM asks, and the questions that its calls make."""

    def multiple_choice(self, **arguments: object) -> PromptChatApiContentChoice:
        """The question of a call of ask_multiple_choice."""
        values = {"question": "Where?", "options": ["Rome", "Oslo", "Lima"], **arguments}
        return content_choice_of(ASK_MULTIPLE_CHOICE, values, "m1")

    def test_the_tools_describe_their_arguments(self):
        """Test that each tool's parameters are the arguments that Smarter reads."""
        for tool, model in ((pair_tool(), PairArguments), (multiple_choice_tool(), MultipleChoiceArguments)):
            function = tool["function"]
            with self.subTest(tool=function["name"]):
                self.assertEqual(set(function["parameters"]["properties"]), set(model.model_fields))
                required = {name for name, field in model.model_fields.items() if field.is_required()}
                self.assertEqual(set(function["parameters"]["required"]), required)

    def test_pair(self):
        choice = content_choice_of(OFFER_PAIR, PAIR, "m1")
        self.assertEqual((choice.kind, choice.min_picks, choice.max_picks), ("pair", 0, 2))
        self.assertTrue(choice.allow_no_opinion)
        self.assertEqual([option.title for option in choice.options], ["Sea", "Snow"])
        self.assertEqual((choice.smarter_message_id, choice.status), ("m1", "waiting"))

    def test_multiple_choice(self):
        choice = self.multiple_choice()
        self.assertEqual((choice.kind, choice.min_picks, choice.max_picks), ("multiple_choice", 1, 1))
        self.assertFalse(choice.allow_other)

    def test_too_many_picks_means_all_of_them(self):
        choice = self.multiple_choice(min_picks=9, max_picks=9)
        self.assertEqual((choice.min_picks, choice.max_picks), (3, 3))
        self.assertEqual(self.multiple_choice(max_picks=9, allow_other=True).max_picks, 4)
        # the fewest are never more than the most.
        self.assertEqual(self.multiple_choice(min_picks=3, max_picks=2).min_picks, 2)

    def test_invalid_questions(self):
        too_many = [f"option {number}" for number in range(MAX_CONTENT_CHOICE_OPTIONS + 1)]
        for arguments in (
            {"options": ["Rome"]},
            {"options": too_many},
            {"options": ["Rome", "rome"]},
            {"options": ["Rome", ""]},
            {"question": " "},
            {"max_picks": 0},
        ):
            with self.subTest(arguments=arguments), self.assertRaises(SmarterValueError):
                self.multiple_choice(**arguments)
        for pair in ("not an object", {"question": "Which one?", "options": [{"title": "Sea", "content": "x"}]}):
            with self.subTest(pair=pair), self.assertRaises(SmarterValueError):
                content_choice_of(OFFER_PAIR, pair, "m1")

    def test_the_error_says_what_to_correct(self):
        with self.assertRaisesRegex(SmarterValueError, "options: List should have at least 2 items"):
            self.multiple_choice(options=["Rome"])

    def test_shown_only_within_the_context(self):
        self.assertFalse(content_choices_shown())
        with content_choices_context(True):
            self.assertTrue(content_choices_shown())
        self.assertFalse(content_choices_shown())

    def test_the_client_says_that_it_can_display_them(self):
        for header, expected in (
            ("chat-contract-v2, content-choices", True),
            ("Content-Choices", True),
            ("chat-contract-v2", False),
            ("", False),
        ):
            with self.subTest(header=header):
                request = RequestFactory().post("/", headers={"X-Smarter-Capabilities": header})
                self.assertEqual(displays_content_choices(request), expected)


class TestContentChoiceAnswers(SmarterTestBase):
    """Test the answers that a question takes, and what the LLM reads of them."""

    def question(self, kind: str = "multiple_choice", **fields: object) -> ContentChoice:
        """A question that isn't saved."""
        options = [{"title": title, "content": ""} for title in ("Rome", "Oslo", "Lima")]
        if kind == "pair":
            fields = {"min_picks": 0, "max_picks": 2, **fields}
            options = options[:2]
        return ContentChoice(message_id="m1", kind=kind, question="Where?", options=options, **fields)

    def answer(self, picks: list[int], other: str = "", no_opinion: bool = False) -> PromptChatApiContentChoiceAnswer:
        """An answer to the question."""
        return PromptChatApiContentChoiceAnswer(
            smarter_message_id="m1", picks=picks, other=other, no_opinion=no_opinion
        )

    def test_answers_that_fit(self):
        check_answer(self.question(), self.answer([3]))
        check_answer(self.question(max_picks=2, allow_other=True), self.answer([1], "Paris"))
        check_answer(self.question(allow_other=True), self.answer([], "Paris"))
        for picks in ([], [1], [2], [1, 2]):
            check_answer(self.question("pair"), self.answer(picks))
        check_answer(self.question("pair"), self.answer([], no_opinion=True))

    def test_answers_that_do_not_fit(self):
        for question, answer, error in (
            (self.question(), self.answer([4]), "no option 4"),
            (self.question(), self.answer([0]), "no option 0"),
            (self.question(), self.answer([]), "from 1 to 1 picks"),
            (self.question(), self.answer([1, 2]), "from 1 to 1 picks"),
            (self.question(max_picks=2), self.answer([1, 1]), "twice"),
            (self.question(), self.answer([], "Paris"), "only its own options"),
            (self.question(allow_other=True), self.answer([1], "Paris"), "from 1 to 1 picks"),
            (self.question(), self.answer([1], no_opinion=True), "no answer of no opinion"),
            (self.question("pair"), self.answer([1], no_opinion=True), "picks no option"),
            # an Interview's pair scores its picks, so it takes none of no opinion.
            (self.question("pair", interview_session_id=1), self.answer([], no_opinion=True), "no answer of no"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(SmarterValueError, error):
                check_answer(question, answer)

    def test_what_the_llm_reads(self):
        for question, answer, expected in (
            (self.question("pair"), self.answer([2]), 'The user prefers option 2 ("Oslo").'),
            (self.question("pair"), self.answer([]), "The user likes neither of the two options."),
            (self.question("pair"), self.answer([], no_opinion=True), "no opinion either way"),
            (self.question("pair"), self.answer([1, 2]), 'both option 1 ("Rome") and option 2 ("Oslo")'),
            (self.question(), self.answer([3]), 'The user picked option 3 ("Lima").'),
            (self.question(), self.answer([], "Paris"), "wrote an answer of their own"),
            (self.question(), self.answer([1], "Paris"), 'option 1 ("Rome"), and also wrote an answer'),
        ):
            with self.subTest(expected=expected):
                text = answer_text(question, answer)
                self.assertIn(expected, text)
                # the input guardrails haven't screened what the person wrote.
                self.assertNotIn("Paris", text)


class TestSavedContentChoices(TestAccountMixin):
    """Test the questions of a session, as its history returns them."""

    def saved(self, answer: Optional[SmarterDictType] = None) -> ContentChoice:
        """A saved question, with the answer given."""
        llmclient = LLMClient.objects.create(
            name=f"test_content_choices_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(Prompt.objects.filter(pk=prompt.pk).delete)
        row = ContentChoice.objects.create(
            prompt=prompt,
            message_id="m1",
            tool_call_id="call_1",
            kind=ContentChoice.Kinds.PAIR,
            question="Which one?",
            options=PAIR["options"],
            min_picks=0,
            max_picks=2,
        )
        if answer is not None:
            ContentChoiceAnswer.objects.create(content_choice=row, **answer)
        return ContentChoice.objects.select_related("answer").get(pk=row.pk)

    def test_waiting_and_skipped(self):
        row = self.saved()
        self.assertEqual(content_choice_from_model(row, waiting=True).status, "waiting")
        skipped = content_choice_from_model(row, waiting=False)
        self.assertEqual(skipped.status, "skipped")
        self.assertIsNone(skipped.answer)
        self.assertIn("m1", str(row))

    def test_answered(self):
        row = self.saved({"picks": [2]})
        choice = content_choice_from_model(row, waiting=False)
        self.assertEqual(choice.status, "answered")
        self.assertTrue(choice.allow_no_opinion)
        self.assertFalse(choice.answer.no_opinion if choice.answer else True)
        self.assertEqual(choice.answer.picks if choice.answer else None, [2])
        self.assertEqual(choice.options[0].content, "# Sea")
        self.assertIn("[2]", str(row.answer))  # type: ignore[attr-defined]

    def test_answered_with_no_opinion(self):
        row = self.saved({"picks": [], "no_opinion": True})
        choice = content_choice_from_model(row, waiting=False)
        self.assertTrue(choice.answer.no_opinion if choice.answer else False)

    def history(self, row: ContentChoice, thread: list[SmarterThreadMessage]) -> list[SmarterDictType]:
        """The questions of the session's configuration, when its stored thread is the one given."""
        LLMClient.objects.filter(pk=row.prompt.llmclient.pk).update(deployed=True)
        llmclient = LLMClient.objects.get(pk=row.prompt.llmclient.pk)
        PromptHistory.objects.create(prompt=row.prompt, request={}, response={}, messages=thread)
        host = f"test.{self.account.account_number}.{smarter_settings.environment_api_domain}"
        data = {"session_key": row.prompt.session_key}
        request = RequestFactory().post("/config/", data=data, content_type="application/json", HTTP_HOST=host)
        request.user = AnonymousUser()
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch(f"{CONFIG_VIEW}.get_cached_llmclient_by_request", return_value=llmclient),
        ):
            response = PromptConfigView.as_view()(request)
        questions = json.loads(response.content)["data"]["history"]["content_choices"]  # type: ignore[attr-defined]
        return [question[_InternalKeys.SMARTER_CONTENT_CHOICE_KEY] for question in questions]

    def test_the_configuration_restores_a_question_that_waits(self):
        row = self.saved()
        function = Function(name=OFFER_PAIR, arguments=json.dumps(PAIR))
        call = ChatCompletionMessageToolCall(id="call_1", type="function", function=function)
        thread: list[SmarterThreadMessage] = [assistant_message_of(reply_message(tool_calls=[call]))]
        question = self.history(row, thread)[0]
        self.assertEqual((question["smarter_message_id"], question["status"]), ("m1", "waiting"))

    def test_the_configuration_has_the_answers(self):
        question = self.history(self.saved({"picks": []}), [user_message("Neither.")])[0]
        self.assertEqual((question["status"], question["answer"]["picks"]), ("answered", []))
