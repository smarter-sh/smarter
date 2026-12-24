"""Test how an Interview's steps are found: :mod:`smarter.apps.frontoffice.interview.engine.lookups`."""

from smarter.apps.frontoffice.interview.engine.lookups import (
    first_step,
    picked_options,
    step_named,
    steps_of,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestLookups(SmarterTestBase):
    """Test the steps in order, by name, the first step, and the options that a person picked."""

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

    def test_picked_options(self):
        lists = step_named(self.quiz, "lists")
        self.assertEqual(picked_options(lists, [2]), ["3"])
