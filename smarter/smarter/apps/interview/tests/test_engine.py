"""Test the rules that run an Interview: :mod:`smarter.apps.interview.engine`."""

from smarter.apps.interview.engine import (
    Outcome,
    choice_outcome,
    first_step,
    graded_outcome,
    next_step_name,
    passed,
    rating_outcome,
    step_named,
    steps_of,
)
from smarter.apps.interview.manifest.models.interview.const import END
from smarter.apps.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestEngine(SmarterTestBase):
    """Test the first step, the outcome of each kind of answer, the next step and the passing score."""

    def setUp(self):
        super().setUp()
        self.quiz = interview_of("quiz.yaml")
        self.survey = interview_of("survey.yaml")

    def test_steps_in_order(self):
        self.assertEqual(
            [step.name for step in steps_of(self.survey)], ["welcome", "style", "topics", "experience", "projects"]
        )

    def test_first_step(self):
        self.assertEqual(first_step(self.quiz).name, "lists")
        self.assertEqual(first_step(self.survey).name, "welcome")

    def test_step_named(self):
        self.assertEqual(step_named(self.quiz, "explain_loop").type, "text")
        with self.assertRaises(KeyError):
            step_named(self.quiz, "nowhere")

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

    def test_the_first_matching_rule_decides(self):
        lists = step_named(self.quiz, "lists")
        self.assertEqual(next_step_name(self.quiz, lists, choice_outcome(lists, [2], "")), "explain_loop")
        self.assertEqual(next_step_name(self.quiz, lists, choice_outcome(lists, [1], "")), "lists_easier")

    def test_a_rating_can_end_early(self):
        experience = step_named(self.survey, "experience")
        self.assertEqual(next_step_name(self.survey, experience, rating_outcome(2)), END)
        self.assertEqual(next_step_name(self.survey, experience, rating_outcome(4)), "projects")

    def test_without_a_rule_the_list_goes_on(self):
        welcome = step_named(self.survey, "welcome")
        self.assertEqual(next_step_name(self.survey, welcome, Outcome()), "style")
        projects = step_named(self.survey, "projects")
        self.assertEqual(next_step_name(self.survey, projects, Outcome()), END)

    def test_passing_score(self):
        self.assertTrue(passed(self.quiz, 7, 10))
        self.assertFalse(passed(self.quiz, 6.5, 10))
        self.assertTrue(passed(self.quiz, 0, 0))
        self.quiz.quiz = None
        self.assertTrue(passed(self.quiz, 7, 10))
