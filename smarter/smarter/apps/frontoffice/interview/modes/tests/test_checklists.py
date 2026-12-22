"""Test a checklist's checks: :mod:`smarter.apps.frontoffice.interview.modes.checklists`."""

from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.modes import (
    check_answer_from_words,
    check_error,
    check_result,
)
from smarter.apps.frontoffice.interview.modes.tests.helpers import ModesTestBase
from smarter.apps.frontoffice.interview.steps import content_choice_for
from smarter.apps.frontoffice.interview.tests.helpers import interview_of


class TestChecklists(ModesTestBase):
    """Test a check's result, its answer in words, and a failure without a note."""

    def test_checks(self):
        """Test a check's results, its words, and the note that a failure needs."""
        self.assertEqual([check_result([1]), check_result([2]), check_result([3])], ["pass", "fail", "na"])
        self.assertEqual(check_error([1], ""), "")
        self.assertEqual(check_error([2], "  "), "Please say what is wrong.")
        self.assertEqual(check_error([2], "It is blocked."), "")
        self.assertIn("Please pick one", check_error([1, 3], ""))
        self.assertEqual(check_answer_from_words("Pass"), ([1], ""))
        self.assertEqual(check_answer_from_words("fail: the door is blocked."), ([2], "the door is blocked"))
        self.assertEqual(check_answer_from_words("N/A"), ([3], ""))
        self.assertEqual(check_answer_from_words("2 - it is empty"), ([2], "it is empty"))
        self.assertIsNone(check_answer_from_words("maybe"))

    def test_a_check_question(self):
        """Test that a check is a question of its own kind: one of three results, and a note."""
        exits = step_named(interview_of("checklist.yaml"), "exits")
        question = content_choice_for(exits, "msg-check")
        self.assertEqual(question.kind, "check")
        self.assertEqual([option.title for option in question.options], ["Pass", "Fail", "Doesn't apply"])
        self.assertEqual((question.min_picks, question.max_picks, question.allow_other), (1, 2, True))
