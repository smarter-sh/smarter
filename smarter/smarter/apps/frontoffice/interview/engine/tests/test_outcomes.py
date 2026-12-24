"""Test what an answer earns: :mod:`smarter.apps.frontoffice.interview.engine.outcomes`."""

from smarter.apps.frontoffice.interview.engine.lookups import step_named
from smarter.apps.frontoffice.interview.engine.outcomes import (
    choice_outcome,
    graded_outcome,
    passed,
    rating_outcome,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestOutcomes(SmarterTestBase):
    """Test the outcome of each kind of answer, and the passing score."""

    def setUp(self):
        super().setUp()
        self.quiz = interview_of("quiz.yaml")
        self.survey = interview_of("survey.yaml")

    def test_right_and_wrong_choices(self):
        lists = step_named(self.quiz, "lists")
        right = choice_outcome(lists, [2], "")
        self.assertEqual((right.answers, right.correct, right.points), (["3", "correct"], True, 1.0))
        wrong = choice_outcome(lists, [1], "")
        self.assertEqual((wrong.answers, wrong.correct, wrong.points), (["2", "incorrect"], False, 0.0))

    def test_an_answer_of_ones_own_is_not_right(self):
        lists = step_named(self.quiz, "lists")
        self.assertFalse(choice_outcome(lists, [2], "three").correct)

    def test_a_pair(self):
        style = step_named(self.survey, "style")
        self.assertEqual(choice_outcome(style, [2], "").answers, ["A course at my own pace"])
        self.assertEqual(choice_outcome(style, [1, 2], "").answers, ["both"])
        self.assertEqual(choice_outcome(style, [], "").answers, ["neither"])
        self.assertIsNone(choice_outcome(style, [1], "").correct)

    def test_a_rating(self):
        self.assertEqual(rating_outcome(4).answers, ["4"])

    def test_a_graded_answer(self):
        explain = step_named(self.quiz, "explain_loop")
        full = graded_outcome(explain, 2)
        self.assertEqual((full.correct, full.points, full.answers), (True, 2.0, ["correct"]))
        part = graded_outcome(explain, 1.5)
        self.assertEqual((part.correct, part.points), (False, 1.5))
        self.assertEqual(graded_outcome(explain, 9).points, 2.0)
        self.assertEqual(graded_outcome(explain, -1).points, 0.0)

    def test_passing_score(self):
        self.assertTrue(passed(self.quiz, 7, 10))
        self.assertFalse(passed(self.quiz, 6.5, 10))
        self.assertTrue(passed(self.quiz, 0, 0))
        self.quiz.quiz = None
        self.assertTrue(passed(self.quiz, 7, 10))
