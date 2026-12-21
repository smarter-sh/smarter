"""
Test what the modes besides survey and quiz add to a run: :mod:`smarter.apps.interview.modes`.

The functions that read a run's saved answers (its record, a poll's totals, an order's lines) are tested through
whole runs, in ``smarter.apps.provider.tests.test_interview_modes``.
"""

from smarter.apps.interview.engine import step_named
from smarter.apps.interview.modes import (
    CHANGE,
    CONFIRM,
    CONFIRM_STEP,
    InterviewRecordOrder,
    attest_error,
    check_answer_from_words,
    check_error,
    check_result,
    confirm_step,
    field_error,
    format_money,
    format_number,
    is_skipped,
    order_lines,
    order_text,
    shows_totals,
    submission_message,
    submission_of,
)
from smarter.apps.interview.steps import content_choice_for
from smarter.apps.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestModes(SmarterTestBase):
    """Test the checks of fields, checks and signatures, an order's lines, and a submit tool's result."""

    def setUp(self):
        super().setUp()
        self.application = interview_of("application.yaml")
        self.order = interview_of("order.yaml")

    def field(self, name: str):
        """A field of the application."""
        return step_named(self.application, name)

    def test_fields(self):
        """Test that each format accepts its values, and says what to fix in others."""
        cases = {
            "email": ("ada@example.com", "ada at example", "an email address"),
            "age": ("42", "forty", "a number"),
            "start": ("2026-12-20", "next week", "year-month-day"),
            "website": ("https://example.com", "example", "a web address"),
            "phone": ("+1 (604) 555-0100", "call me", "a phone number"),
            "code": ("ABC-123", "abc", "the format"),
        }
        for name, (good, bad, hint) in cases.items():
            with self.subTest(name):
                self.assertEqual(field_error(self.field(name), good), "")
                self.assertIn(hint, field_error(self.field(name), bad))
        self.assertIn("at least 16", field_error(self.field("age"), "15"))
        self.assertIn("at most 120", field_error(self.field("age"), "121"))
        self.assertEqual(field_error(self.field("email"), "  "), "Please answer the question.")

    def test_skipping_a_field(self):
        """Test that only a field that isn't required may be skipped."""
        self.assertTrue(is_skipped(self.field("website"), " Skip "))
        self.assertEqual(field_error(self.field("website"), "skip"), "")
        self.assertFalse(is_skipped(self.field("email"), "skip"))
        self.assertIn("an email address", field_error(self.field("email"), "skip"))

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

    def test_a_signature(self):
        """Test that an attestation is signed with a full name."""
        self.assertEqual(attest_error("Ada Lovelace"), "")
        self.assertIn("full name", attest_error(" A "))

    def test_an_order(self):
        """Test an order's lines, its total and its text."""
        pizzas = step_named(self.order, "pizzas")
        lines = order_lines(pizzas, [1, 3, 1])
        self.assertEqual(
            [(line.item, line.quantity, line.total) for line in lines],
            [("Margherita", 2, 25.0), ("Garlic bread", 1, 4.0)],
        )
        order = InterviewRecordOrder(currency="EUR", lines=lines, total=29.0)
        self.assertEqual(
            order_text(order), "- 2 × Margherita: 25.00 EUR\n- 1 × Garlic bread: 4.00 EUR\n\nTotal: 29.00 EUR"
        )
        self.assertEqual(order_text(InterviewRecordOrder(currency="EUR", total=0)), "- Nothing\n\nTotal: 0.00 EUR")
        self.assertEqual(format_money(12.5, "USD"), "12.50 USD")
        self.assertEqual((format_number(3.0), format_number(2.5)), ("3", "2.5"))

    def test_the_confirmation(self):
        """Test the step that confirms an order."""
        step = confirm_step("Place it?")
        self.assertEqual((step.name, step.option_texts, step.prompt), (CONFIRM_STEP, [CONFIRM, CHANGE], "Place it?"))

    def test_a_submission(self):
        """Test that a submit tool refuses a record with a JSON status of rejected, and accepts it otherwise."""
        rejected = submission_of("book_session", '{"status": "rejected", "reason": "That time is taken."}')
        self.assertEqual((rejected.status, rejected.reason), ("rejected", "That time is taken."))
        accepted = submission_of("place_order", '{"status": "ok", "message": "Your order is 29.00 EUR."}')
        self.assertEqual((accepted.status, submission_message(accepted)), ("accepted", "Your order is 29.00 EUR."))
        plain = submission_of("place_order", "Thanks!")
        self.assertEqual((plain.status, plain.result, submission_message(plain)), ("accepted", "Thanks!", ""))

    def test_when_a_poll_shows_its_totals(self):
        """Test showResults."""
        poll = interview_of("poll.yaml")
        self.assertTrue(shows_totals(poll, "afterVote"))
        self.assertFalse(shows_totals(poll, "atEnd"))
        poll.poll = {}
        self.assertTrue(shows_totals(poll, "afterVote"))
        self.assertFalse(shows_totals(self.order, "afterVote"))
