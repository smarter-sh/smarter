"""
Test that an LLMClient's Interview runs in its chat sessions, step by step, without the LLM.

This tests :class:`~smarter.apps.frontoffice.interview.runner.runner.InterviewRunner`,
whose only call to an LLM, the grading of a quiz's text answers, is faked.
"""

import secrets
from datetime import timedelta
from typing import Optional
from unittest import mock

from django.utils import timezone
from pydantic import SecretStr

from smarter.apps.backoffice.harness.base.content_choices import (
    NOTHING_WAITS,
)
from smarter.apps.backoffice.harness.base.interviews import (
    InterviewTurn,
)
from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.prompt.content_choices import content_choices_context
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    Prompt,
)
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view import (
    PromptConfigView,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.apis import (
    openai as api_module,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    message_id_of,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.interview.engine.notes import NOTE_SOURCE
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.runner.modes import (
    SIGN_IN_TO_TAKE_QUIZ_TEXT,
)
from smarter.apps.frontoffice.interview.runner.runner import (
    INTERVIEW_RESPONSE_ID,
    NO_ATTEMPTS_LEFT_TEXT,
    InterviewRunner,
)
from smarter.apps.frontoffice.interview.steps import PICK_AN_OPTION_TEXT
from smarter.apps.frontoffice.interview.tests.base_classes import (
    TestInterviewQueuedTasksMixin,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import reply, user_message
from smarter.lib.typing import SmarterDictType, required


def runner_of(harness: SmarterHarness) -> InterviewRunner:
    """The runner of the prompt's Interview, which the harness loads by its dotted path."""
    runner = harness.interview
    assert isinstance(runner, InterviewRunner)
    return runner


class InterviewPromptTestBase(TestAccountMixin, TestPromptQueuedTasksMixin, TestInterviewQueuedTasksMixin):
    """A chat session of an LLMClient with an Interview, and the helpers that send its messages, as the harness does."""

    def setUp(self):
        super().setUp()
        self.survey = self.saved("survey.yaml")
        self.quiz = self.saved("quiz.yaml")
        self.llmclient = LLMClient.objects.create(
            name=f"test_interviews_{self.hash_suffix}", user_profile=self.user_profile, interview=self.survey
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.prompt = self.new_prompt()
        self.thread: list[SmarterThreadMessage] = []

    def saved(self, filename: str) -> Interview:
        """A saved Interview of a test manifest, owned by the test's user."""
        interview = interview_of(filename)
        interview.name = f"{interview.name}_{self.hash_suffix}"
        interview.user_profile = self.user_profile
        interview.save()
        self.addCleanup(Interview.objects.filter(pk=interview.pk).delete)
        return interview

    def new_prompt(self, end_user: str = "") -> Prompt:
        """A new chat session of the LLMClient."""
        prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
            end_user=end_user,
        )
        self.addCleanup(Prompt.objects.filter(pk=prompt.pk).delete)
        return prompt

    def provider(self) -> SmarterHarness:
        """A harness for the session."""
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
        provider.model = "gpt-6-luna"
        provider.serialized_tool_calls = []
        return provider

    def send(
        self, text: str, picks: Optional[list[int]] = None, other: str = "", shown: bool = True
    ) -> tuple[SmarterHarness, Optional[InterviewTurn]]:
        """
        Send the session's next message, with an answer to the step that waits if picks are given.

        As the harness does, Smarter's reply is added to the thread, and the step that it shows is saved.
        """
        provider = self.provider()
        data: SmarterDictType = {"messages": [user_message(text)]}
        if picks is not None:
            data[_InternalKeys.SMARTER_CONTENT_CHOICE_ANSWER_KEY] = {
                "smarter_message_id": self.waiting_message_id(),
                "picks": picks,
                "other": other,
            }
        provider.data = data  # type: ignore[assignment]
        turn: Optional[InterviewTurn] = None
        with (
            content_choices_context(shown),
            mock.patch.object(SmarterHarness, "prepare_settings"),
            mock.patch.object(SmarterHarness, "prepare_tools"),
            mock.patch.object(SmarterHarness, "saved_thread", list(self.thread)),
            mock.patch.object(SmarterHarness, "handle_input_guardrails"),
        ):
            try:
                provider.prepare_prompt()
            except InterviewTurn as raised:
                turn = raised
                provider.append_openai_response(raised.response)
                runner_of(provider).record_step()
        self.end_prompt(provider)
        self.thread = list(required(provider.messages, "messages"))
        return provider, turn

    def end_prompt(self, provider: SmarterHarness) -> None:
        """
        End a prompt, as finish_prompt() does: queue the save of the run that it changed.

        Then save the run, its questions and their answers, as the worker would, the run first.
        """
        runner_of(provider).save_run()
        self.save_interview_sessions()
        self.save_content_choices()

    def waiting_message_id(self) -> str:
        """The id of the message that shows the step that waits."""
        row = ContentChoice.objects.filter(prompt=self.prompt, answer__isnull=True).order_by("-id").first()
        return required(row, "row").message_id

    def reply_text(self, turn: Optional[InterviewTurn]) -> str:
        """Smarter's reply."""
        response = required(turn, "turn").response
        return response.choices[0].message.content or ""

    def notes(self) -> list[str]:
        """The texts of the Smarter notes in the thread, which the workbench shows in sandbox mode."""
        texts = []
        for message in self.thread:
            if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) != OpenAIMessageKeys.SMARTER_MESSAGE_KEY:
                continue
            # each of them names the Interview as its source, for Smarter Chat's style of the Interview's notes.
            self.assertEqual(message.get(OpenAIMessageKeys.SMARTER_SOURCE_KEY), NOTE_SOURCE)
            texts.append(str(message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY)))
        return texts

    def answer_of(self, row: ContentChoice) -> ContentChoiceAnswer:
        """The answer to a question."""
        return ContentChoiceAnswer.objects.get(content_choice=row)

    def session_run(self) -> InterviewSession:
        """The session's run."""
        return InterviewSession.objects.get(prompt=self.prompt)

    def use_quiz(self, **settings) -> None:
        """Hold the quiz instead of the survey, with its settings overridden."""
        self.quiz.quiz = {**(self.quiz.quiz or {}), **settings}
        self.quiz.save()
        self.llmclient.interview = self.quiz
        self.llmclient.save()

    def graded(self, points: float):
        """A fake of the LLM, which gives an answer these points."""
        return mock.patch.object(
            api_module.openai.chat.completions, "create", return_value=reply([f'{{"points": {points}}}'])
        )


class TestInterviewsPrompt(InterviewPromptTestBase):
    """Test a survey and a quiz from their first message to their result."""

    def test_a_survey_from_start_to_finish(self):
        provider, turn = self.send("Hello")
        self.assertEqual(self.reply_text(turn), "A few questions will help us to suggest a course.")
        self.assertEqual(required(turn, "turn").response.id, INTERVIEW_RESPONSE_ID)
        welcome = ContentChoice.objects.get(prompt=self.prompt)
        self.assertEqual((welcome.kind, welcome.step, welcome.tool_call_id), ("content", "welcome", ""))
        self.assertEqual(welcome.message_id, message_id_of(self.thread[-1]))
        self.assertEqual(required(provider.content_choice, "content_choice").kind, "content")
        progress = required(provider.interview_progress, "progress")
        self.assertEqual((progress.status, progress.answered, progress.steps), ("in_progress", 0, 5))

        _, turn = self.send("Continue", picks=[])
        self.assertEqual(self.reply_text(turn), "Which one appeals to you more?")
        _, turn = self.send("Option 2", picks=[2])
        self.assertEqual(self.reply_text(turn), "What would you like to learn?")
        _, turn = self.send("Python, French", picks=[1], other="French")
        self.assertEqual(self.reply_text(turn), "How much programming have you done?")
        _, turn = self.send("4", picks=[4])
        self.assertEqual(self.reply_text(turn), "What have you built?")
        provider, turn = self.send("A game.", picks=[], other="A game.")
        self.assertEqual(self.reply_text(turn), "Thank you. That's the end of the survey.")
        self.assertIsNone(provider.content_choice)

        run = self.session_run()
        self.assertEqual((run.status, run.current_step, run.score, run.passed), ("finished", "", None, None))
        answers = ContentChoice.objects.filter(interview_session=run).order_by("id")
        self.assertEqual([self.answer_of(row).picks for row in answers], [[], [2], [1], [4], []])
        self.assertEqual(self.answer_of(answers[2]).other, "French")
        self.assertEqual(self.answer_of(answers[4]).other, "A game.")

    def test_a_finished_survey_lets_the_llm_chat(self):
        run = InterviewSession.objects.create(
            prompt=self.prompt, interview=self.survey, status=InterviewSession.Statuses.FINISHED
        )
        self.addCleanup(InterviewSession.objects.filter(pk=run.pk).delete)
        provider, turn = self.send("Which course suits me?")
        self.assertIsNone(turn)
        self.assertIsNone(provider.interview_progress)

    def test_a_rule_ends_the_survey_early(self):
        self.send("Hello")
        self.send("Continue", picks=[])
        self.send("Option 1", picks=[1])
        self.send("Python", picks=[1])
        _, turn = self.send("2", picks=[2])
        self.assertEqual(self.reply_text(turn), "Thank you. That's the end of the survey.")

    def test_a_survey_lets_the_llm_answer_a_question(self):
        self.send("Hello")
        self.send("Continue", picks=[])
        provider, turn = self.send("What is a live classroom?")
        self.assertIsNone(turn)
        self.assertEqual(required(provider.interview_progress, "progress").answered, 1)
        self.assertEqual(self.session_run().current_step, "style")

    def test_words_answer_a_chat_that_shows_no_questions(self):
        _, turn = self.send("Hello", shown=False)
        self.assertIn("Send any message to continue.", self.reply_text(turn))
        _, turn = self.send("ok", shown=False)
        self.assertIn("1. A live classroom", self.reply_text(turn))
        _, turn = self.send("both", shown=False)
        self.assertIn("1. Python", self.reply_text(turn))
        row = ContentChoice.objects.get(prompt=self.prompt, step="style")
        self.assertEqual(self.answer_of(row).picks, [1, 2])

    def test_an_answer_to_another_message(self):
        self.send("Hello")
        provider = self.provider()
        provider.data = {  # type: ignore[assignment]
            "messages": [user_message("Continue")],
            _InternalKeys.SMARTER_CONTENT_CHOICE_ANSWER_KEY: {"smarter_message_id": "other", "picks": []},
        }
        with (
            mock.patch.object(SmarterHarness, "prepare_settings"),
            mock.patch.object(SmarterHarness, "saved_thread", list(self.thread)),
            mock.patch.object(SmarterHarness, "handle_input_guardrails"),
            self.assertRaises(SmarterValueError) as raised,
        ):
            provider.prepare_prompt()
        self.assertEqual(raised.exception.message, NOTHING_WAITS)

    def test_a_quiz_from_start_to_finish(self):
        self.use_quiz()
        _, turn = self.send("Start")
        self.assertEqual(self.reply_text(turn), "What does len([1, 2, 3]) return?")
        run = self.session_run()
        self.assertEqual(run.attempt, 1)
        self.assertIsNotNone(run.deadline)
        # a wrong answer leads to an easier question.
        _, turn = self.send("2", picks=[1])
        self.assertEqual(self.reply_text(turn), "Which of these is a list?")
        _, turn = self.send("[1, 2]", picks=[1])
        self.assertEqual(self.reply_text(turn), "In your own words, what does a for loop do?")
        answer = "It runs the code once for each item."
        with self.graded(2) as create:
            provider, turn = self.send(answer, picks=[], other=answer)
        self.assertIn(answer, str(create.call_args.kwargs["messages"]))
        text = self.reply_text(turn)
        self.assertIn("You scored 3 of 4 points.", text)
        self.assertIn("You passed: the passing score is 70%.", text)
        self.assertIn("Your answer: 2. The right answer: 3.", text)
        self.assertIn("Points: 2 of 2.", text)
        run = self.session_run()
        self.assertEqual((run.status, run.score, run.max_score, run.passed), ("finished", 3.0, 4.0, True))
        rows = ContentChoice.objects.filter(interview_session=run).order_by("id")
        self.assertEqual([(row.correct, row.points) for row in rows], [(False, 0.0), (True, 1.0), (True, 2.0)])
        progress = required(provider.interview_progress, "progress")
        self.assertEqual((progress.status, progress.score, progress.passed), ("finished", 3.0, True))
        # the prompt engineer can follow the whole run in the thread's notes.
        notes = self.notes()
        self.assertTrue(notes[0].startswith(f"Smarter started the Interview {self.quiz.name}, a quiz: attempt 1."))
        self.assertEqual(
            notes[1:],
            [
                "Smarter asked step lists, a multipleChoice step.",
                "Smarter saved the answer to step lists: 2. It is wrong: 0 of 1 points.",
                "Step lists's rule for every answer says that step lists_easier follows.",
                "Smarter asked step lists_easier, a multipleChoice step.",
                "Smarter saved the answer to step lists_easier: [1, 2]. It is right: 1 of 1 points.",
                "Step lists_easier's rule for every answer says that step explain_loop follows.",
                "Smarter asked step explain_loop, a text step.",
                "The LLM graded the answer to step explain_loop against its rubric: 2 of 2 points, "
                f"{required(turn, 'turn').response.usage.total_tokens} tokens.",  # type: ignore[union-attr]
                f"Smarter saved the answer to step explain_loop: {answer}. It is right: 2 of 2 points.",
                "No rule of step explain_loop matches the answer, and it is the last step, so the Interview ends.",
                f"The Interview {self.quiz.name} ended: its last step is answered. Score 3 of 4: passed.",
            ],
        )

    def test_a_quiz_that_shows_each_answer(self):
        self.use_quiz(showAnswers="afterEach")
        self.send("Start")
        _, turn = self.send("2", picks=[1])
        self.assertTrue(self.reply_text(turn).startswith("Not quite. The right answer is: 3.\n\nWhich of these"))
        _, turn = self.send("[1, 2]", picks=[1])
        self.assertTrue(self.reply_text(turn).startswith("That's right."))
        with self.graded(1):
            _, turn = self.send("It loops.", picks=[], other="It loops.")
        text = self.reply_text(turn)
        self.assertTrue(text.startswith("That answer earned 1 of 2 points."))
        self.assertIn("You didn't pass", text)
        self.assertNotIn("The right answer:", text)

    def test_a_quiz_asks_again(self):
        self.use_quiz()
        self.send("Start")
        _, turn = self.send("What is len?")
        self.assertTrue(self.reply_text(turn).startswith(PICK_AN_OPTION_TEXT))
        self.assertEqual(ContentChoice.objects.filter(prompt=self.prompt, step="lists").count(), 2)
        _, turn = self.send("3", picks=[2])
        self.assertEqual(self.reply_text(turn), "In your own words, what does a for loop do?")
        with self.graded(2):
            _, turn = self.send("It repeats.", picks=[], other="It repeats.")
        # the step that was asked again counts once, in the score and in the review.
        text = self.reply_text(turn)
        self.assertIn("You scored 3 of 3 points.", text)
        self.assertEqual(text.count("What does len"), 1)

    def test_the_time_runs_out(self):
        self.use_quiz()
        self.send("Start")
        run = self.session_run()
        run.deadline = timezone.now() - timedelta(minutes=1)
        run.save()
        _, turn = self.send("3", picks=[2])
        text = self.reply_text(turn)
        self.assertTrue(text.startswith("The time for this quiz is up."))
        self.assertIn("You scored 0 of 1 points.", text)
        self.assertEqual(self.session_run().status, "timed_out")

    def test_a_user_with_no_attempts_left(self):
        self.use_quiz(maxAttempts=2)
        for _ in range(2):
            earlier = self.new_prompt(end_user="user-hash")
            InterviewSession.objects.create(prompt=earlier, interview=self.quiz)
        self.prompt = self.new_prompt(end_user="user-hash")
        _, turn = self.send("Start")
        self.assertEqual(self.reply_text(turn), NO_ATTEMPTS_LEFT_TEXT)
        self.assertFalse(InterviewSession.objects.filter(prompt=self.prompt).exists())

    def test_a_quiz_that_requires_sign_in(self):
        """An anonymous person is asked to sign in, and a signed-in one may take the quiz (issue #1320)."""
        self.use_quiz(requireSignIn=True, maxAttempts=1)
        _, turn = self.send("Start")
        self.assertEqual(self.reply_text(turn), SIGN_IN_TO_TAKE_QUIZ_TEXT)
        self.assertFalse(InterviewSession.objects.filter(prompt=self.prompt).exists())
        self.assertFalse(ContentChoice.objects.filter(prompt=self.prompt).exists())

        self.prompt = self.new_prompt(end_user="user-hash")
        self.thread = []
        self.send("Start")
        self.assertEqual(self.session_run().attempt, 1)

        # the limit then holds in every other session of the same person.
        self.prompt = self.new_prompt(end_user="user-hash")
        self.thread = []
        _, turn = self.send("Start")
        self.assertEqual(self.reply_text(turn), NO_ATTEMPTS_LEFT_TEXT)

    def test_an_anonymous_person_may_take_a_quiz_by_default(self):
        """Without requireSignIn, an anonymous person may take a quiz that has maxAttempts."""
        self.use_quiz(maxAttempts=1)
        self.send("Start")
        self.assertEqual(self.session_run().attempt, 1)

    def test_attempts_are_counted(self):
        self.use_quiz(maxAttempts=3)
        earlier = self.new_prompt(end_user="user-hash")
        InterviewSession.objects.create(prompt=earlier, interview=self.quiz)
        self.prompt = self.new_prompt(end_user="user-hash")
        self.send("Start")
        self.assertEqual(self.session_run().attempt, 2)

    def test_a_step_that_is_gone(self):
        self.send("Hello")
        run = self.session_run()
        run.current_step = "removed"
        run.save()
        _, turn = self.send("Continue")
        self.assertEqual(self.reply_text(turn), "Thank you. That's the end of the survey.")

    def test_no_interview(self):
        self.llmclient.interview = None
        self.llmclient.save()
        provider, turn = self.send("Hello")
        self.assertIsNone(turn)
        self.assertFalse(InterviewSession.objects.filter(prompt=self.prompt).exists())
        self.assertIsNone(provider.interview_progress)

    def test_the_history_restores_the_step_that_waits(self):
        self.send("Hello")
        self.send("Continue", picks=[])
        waiting = ContentChoice.objects.get(prompt=self.prompt, step="style")
        self.assertEqual(PromptConfigView.waiting_interview_step(self.prompt), waiting.pk)
        run = self.session_run()
        run.status = InterviewSession.Statuses.FINISHED
        run.save()
        self.assertIsNone(PromptConfigView.waiting_interview_step(self.prompt))
