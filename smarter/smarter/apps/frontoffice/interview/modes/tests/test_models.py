"""Test the record of a finished run: :mod:`smarter.apps.frontoffice.interview.modes.models`."""

from smarter.apps.frontoffice.interview.formats.addresses import InterviewAddress
from smarter.apps.frontoffice.interview.modes.models import (
    InterviewRecord,
    InterviewRecordAnswer,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

ADDRESS = InterviewAddress(line1="100 Main St", city="Vancouver", region="BC", country="CA")
"""An address, sorted into its parts."""


class TestModels(SmarterTestBase):
    """Test an answer's typed value, as text and as the JSON that a run saves."""

    def test_value_text(self):
        """An address is one line, a date and time is itself, and an answer without a value has no text."""
        address = InterviewRecordAnswer(
            step="address", question="Where?", other="100 main st, vancouver", value=ADDRESS
        )
        self.assertEqual(address.value_text(), "100 Main St, Vancouver, BC, CA")
        when = "2027-01-01T10:00:00-05:00"
        self.assertEqual(InterviewRecordAnswer(step="when", question="When?", value=when).value_text(), when)
        self.assertEqual(InterviewRecordAnswer(step="name", question="Who?", other="Ada").value_text(), "")

    def test_a_saved_record(self):
        """A record is saved as JSON: its address is read back as an address, and its date and time as text."""
        answers = [
            InterviewRecordAnswer(step="address", question="Where?", value=ADDRESS),
            InterviewRecordAnswer(step="when", question="When?", value="2027-01-01T10:00:00-05:00"),
        ]
        saved = InterviewRecord(interview="a", version="1.0.0", mode="booking", run=1, answers=answers)
        restored = InterviewRecord.model_validate(saved.model_dump(mode="json"))
        self.assertEqual(restored.answers[0].value, ADDRESS)
        self.assertEqual(restored.answers[1].value, "2027-01-01T10:00:00-05:00")
