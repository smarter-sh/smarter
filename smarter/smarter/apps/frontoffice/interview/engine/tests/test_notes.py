"""Test the notes that tell a prompt engineer what an Interview did: :mod:`smarter.apps.frontoffice.interview.engine.notes`."""

from datetime import datetime, timezone

from smarter.apps.frontoffice.interview.engine.lookups import step_named
from smarter.apps.frontoffice.interview.engine.notes import (
    answered_note,
    asked_note,
    ended_note,
    generated_note,
    generation_failed_note,
    graded_note,
    next_step_note,
    no_attempts_note,
    sorted_address_note,
    started_note,
    unanswered_note,
)
from smarter.apps.frontoffice.interview.engine.outcomes import Outcome
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecRule,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestNotes(SmarterTestBase):
    """Test each note, for a survey and for a quiz."""

    def setUp(self):
        super().setUp()
        self.quiz = interview_of("quiz.yaml")
        self.survey = interview_of("survey.yaml")
        self.lists = step_named(self.quiz, "lists")

    def test_started(self):
        run = InterviewSession(interview=self.survey, attempt=1)
        self.assertEqual(started_note(run), f"Smarter started the Interview {self.survey.name}, a survey: attempt 1.")
        run = InterviewSession(
            interview=self.quiz, attempt=2, deadline=datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(
            started_note(run),
            f"Smarter started the Interview {self.quiz.name}, a quiz: attempt 2. It ends at 2026-12-20T09:30:00+00:00.",
        )

    def test_no_attempts_left(self):
        self.assertEqual(
            no_attempts_note(self.quiz),
            f"Smarter didn't start the Interview {self.quiz.name}: this user has taken it 3 times.",
        )

    def test_asked_and_unanswered(self):
        self.assertEqual(asked_note(self.lists), "Smarter asked step lists, a multipleChoice step.")
        self.assertIn("so the LLM replies to it, and the step still waits.", unanswered_note(self.lists, True))
        self.assertIn("so Smarter asks it again.", unanswered_note(self.lists, False))

    def test_answered(self):
        self.assertEqual(
            answered_note(self.lists, "3", Outcome(correct=True, points=1.0)),
            "Smarter saved the answer to step lists: 3. It is right: 1 of 1 points.",
        )
        self.assertEqual(
            answered_note(self.lists, "", Outcome()), "Smarter saved the answer to step lists: nothing to answer."
        )

    def test_generated(self):
        self.assertEqual(generated_note(self.lists, [], 80), "The LLM filled in step lists (80 tokens).")
        self.assertEqual(
            generated_note(self.lists, ["stackademy_sql", "search"], 80),
            "The LLM filled in step lists (80 tokens), after calling stackademy_sql, search.",
        )
        self.assertEqual(
            generation_failed_note(self.lists, "the LLM didn't fill in the step.", True),
            "The LLM failed to fill in step lists: the LLM didn't fill in the step. Smarter shows the step as its "
            "manifest declares it.",
        )
        self.assertEqual(
            generation_failed_note(self.lists, "timed out", False),
            "The LLM failed to fill in step lists: timed out. Smarter skips the step.",
        )

    def test_graded(self):
        step = step_named(self.quiz, "explain_loop")
        self.assertEqual(
            graded_note(step, 1.5, 120),
            "The LLM graded the answer to step explain_loop against its rubric: 1.5 of 2 points, 120 tokens.",
        )

    def test_sorted_address(self):
        step = step_named(interview_of("delivery.yaml"), "address")
        self.assertEqual(
            sorted_address_note(step, True, 90),
            "The LLM sorted the address of step address into its parts, 90 tokens.",
        )
        self.assertEqual(
            sorted_address_note(step, False, 40),
            "The LLM found no address in the answer to step address, 40 tokens.",
        )

    def test_next_step(self):
        rule = SAMInterviewSpecRule(when=["correct"], goTo="explain_loop")
        self.assertEqual(
            next_step_note(self.lists, rule, "explain_loop"),
            "Step lists's rule for the answers correct says that step explain_loop follows.",
        )
        ending = SAMInterviewSpecRule(goTo="end")
        self.assertEqual(
            next_step_note(self.lists, ending, "end"),
            "Step lists's rule for every answer says that the Interview ends.",
        )
        self.assertEqual(
            next_step_note(self.lists, None, "lists_easier"),
            "No rule of step lists matches the answer, so step lists_easier follows, the next one in the list.",
        )

    def test_ended(self):
        run = InterviewSession(interview=self.survey)
        self.assertEqual(
            ended_note(run, "its time ran out"), f"The Interview {self.survey.name} ended: its time ran out."
        )
        run = InterviewSession(interview=self.quiz, score=1.0, max_score=4.0, passed=False)
        self.assertEqual(
            ended_note(run, "its last step is answered"),
            f"The Interview {self.quiz.name} ended: its last step is answered. Score 1 of 4: failed.",
        )
