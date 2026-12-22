"""Test what the submit tool said about a run's record: :mod:`smarter.apps.frontoffice.interview.modes.submissions`."""

from smarter.apps.frontoffice.interview.modes import (
    submission_message,
    submission_of,
)
from smarter.apps.frontoffice.interview.modes.tests.helpers import ModesTestBase


class TestSubmissions(ModesTestBase):
    """Test a submit tool's result that accepts the record, and one that refuses it."""

    def test_a_submission(self):
        """Test that a submit tool refuses a record with a JSON status of rejected, and accepts it otherwise."""
        rejected = submission_of("book_session", '{"status": "rejected", "reason": "That time is taken."}')
        self.assertEqual((rejected.status, rejected.reason), ("rejected", "That time is taken."))
        accepted = submission_of("place_order", '{"status": "ok", "message": "Your order is 29.00 EUR."}')
        self.assertEqual((accepted.status, submission_message(accepted)), ("accepted", "Your order is 29.00 EUR."))
        plain = submission_of("place_order", "Thanks!")
        self.assertEqual((plain.status, plain.result, submission_message(plain)), ("accepted", "Thanks!", ""))
