"""Test a poll's totals: :mod:`smarter.apps.frontoffice.interview.modes.polls`."""

from smarter.apps.frontoffice.interview.modes import (
    shows_totals,
)
from smarter.apps.frontoffice.interview.modes.tests.helpers import ModesTestBase
from smarter.apps.frontoffice.interview.tests.helpers import interview_of


class TestPolls(ModesTestBase):
    """Test when a poll shows its totals."""

    def test_when_a_poll_shows_its_totals(self):
        """Test showResults."""
        poll = interview_of("poll.yaml")
        self.assertTrue(shows_totals(poll, "afterVote"))
        self.assertFalse(shows_totals(poll, "atEnd"))
        poll.poll = {}
        self.assertTrue(shows_totals(poll, "afterVote"))
        self.assertFalse(shows_totals(self.order, "afterVote"))
