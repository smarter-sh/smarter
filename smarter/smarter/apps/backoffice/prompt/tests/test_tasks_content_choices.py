"""
Test :mod:`smarter.apps.backoffice.prompt.tasks.content_choices`, the tasks that save questions and their answers.

The tasks are called directly, which runs them synchronously, in this process.
"""

import secrets

from django.core.exceptions import ObjectDoesNotExist

from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    Prompt,
)
from smarter.apps.backoffice.prompt.tasks.content_choices import (
    CONTENT_CHOICE_FIELDS,
    content_choice_fields,
    save_content_choice,
    save_content_choice_answer,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient


class TestContentChoiceTasks(TestAccountMixin):
    """A question is saved by its natural key, and its answer replaces any earlier one."""

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_content_choice_tasks_{cls.hash_suffix}", user_profile=cls.user_profile
        )
        cls.prompt = Prompt.objects.create(
            session_key=f"test_content_choice_tasks_{secrets.token_urlsafe(16)}",
            llmclient=cls.llmclient,
            user_profile=cls.user_profile,
            url="https://localhost:9357/test-content-choice-tasks",
            ip_address="192.1.1.1",
            user_agent="unittest",
        )

    @classmethod
    def tearDownClass(cls):
        cls.prompt.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def tearDown(self):
        ContentChoice.objects.filter(prompt=self.prompt).delete()
        super().tearDown()

    def question(self, message_id: str = "m1") -> ContentChoice:
        row = ContentChoice(
            prompt=self.prompt,
            message_id=message_id,
            kind=ContentChoice.Kinds.MULTIPLE_CHOICE,
            question="Which one?",
            options=[{"title": "A"}, {"title": "B"}],
            min_picks=1,
            max_picks=1,
        )
        return row

    def test_fields(self):
        """The fields are the ones that the prompt sets, as plain values."""
        fields = content_choice_fields(self.question())
        self.assertEqual(tuple(fields), CONTENT_CHOICE_FIELDS)
        self.assertEqual(fields["options"], [{"title": "A"}, {"title": "B"}])

    def test_save_content_choice(self):
        """The task inserts the question, and saves it again in place."""
        fields = content_choice_fields(self.question())
        save_content_choice(self.prompt.id, "m1", fields)
        fields["question"] = "Which one, again?"
        save_content_choice(self.prompt.id, "m1", fields)
        rows = ContentChoice.objects.filter(prompt=self.prompt)
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.get().question, "Which one, again?")
        self.assertIsNone(rows.get().interview_session_id)  # type: ignore[attr-defined]

    def test_an_interviews_question_waits_for_its_run(self):
        """A question of an Interview run that the worker hasn't saved yet raises, and Celery tries it again."""
        with self.assertRaises(ObjectDoesNotExist):
            save_content_choice(self.prompt.id, "m1", content_choice_fields(self.question()), interview=True)

    def test_save_content_choice_answer(self):
        """The answer is saved with its question's grade, and a second answer replaces the first."""
        save_content_choice(self.prompt.id, "m1", content_choice_fields(self.question()))
        save_content_choice_answer(self.prompt.id, "m1", [1], correct=False, points=0.0)
        save_content_choice_answer(self.prompt.id, "m1", [2], other="", correct=True, points=1.0)
        row = ContentChoice.objects.get(prompt=self.prompt, message_id="m1")
        answers = ContentChoiceAnswer.objects.filter(content_choice=row)
        self.assertEqual(answers.count(), 1)
        self.assertEqual(answers.get().picks, [2])
        self.assertTrue(row.correct)
        self.assertEqual(row.points, 1.0)

    def test_an_answer_without_a_grade_leaves_the_question_alone(self):
        save_content_choice(self.prompt.id, "m1", content_choice_fields(self.question()))
        save_content_choice_answer(self.prompt.id, "m1", [], no_opinion=True)
        row = ContentChoice.objects.get(prompt=self.prompt, message_id="m1")
        self.assertTrue(row.answer.no_opinion)  # type: ignore[attr-defined]
        self.assertIsNone(row.correct)
        self.assertIsNone(row.points)

    def test_an_answer_before_its_question_raises(self):
        """Celery tries again an answer whose question the worker hasn't saved yet."""
        with self.assertRaises(ContentChoice.DoesNotExist):
            save_content_choice_answer(self.prompt.id, "not-saved-yet", [1])
