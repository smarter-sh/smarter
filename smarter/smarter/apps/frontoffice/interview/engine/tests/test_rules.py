"""Test which step follows an answer: :mod:`smarter.apps.frontoffice.interview.engine.rules`."""

from smarter.apps.frontoffice.interview.engine.lookups import step_named
from smarter.apps.frontoffice.interview.engine.outcomes import (
    Outcome,
    choice_outcome,
    rating_outcome,
)
from smarter.apps.frontoffice.interview.engine.rules import next_step_name
from smarter.apps.frontoffice.interview.manifest.models.interview.const import END
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestRules(SmarterTestBase):
    """Test that the first matching rule decides, that a rule can end a run, and the order without rules."""

    def setUp(self):
        super().setUp()
        self.quiz = interview_of("quiz.yaml")
        self.survey = interview_of("survey.yaml")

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
