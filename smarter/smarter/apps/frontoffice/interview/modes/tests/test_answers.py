"""Test the answers of a run, as its record gives them: :mod:`smarter.apps.frontoffice.interview.modes.answers`."""

from smarter.apps.frontoffice.interview.formats.addresses import InterviewAddress
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes.answers import record_value
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestAnswers(SmarterTestBase):
    """Test the typed value of an answer, as the run keeps it."""

    def test_record_value(self):
        """An address's parts are an address, a date and time is text, and anything else has no value."""
        parts = {"line1": "100 Main St", "city": "Vancouver", "country": "CA"}
        # record_value() reads only the run's values, so the run needn't be saved.
        run = InterviewSession(values={"address": parts, "when": "2027-01-01T10:00:00+00:00", "blank": ""})
        self.assertEqual(record_value(run, "address"), InterviewAddress(**parts))
        self.assertEqual(record_value(run, "when"), "2027-01-01T10:00:00+00:00")
        self.assertIsNone(record_value(run, "blank"))
        self.assertIsNone(record_value(run, "name"))
