"""
Test the typed values of an Interview's fields, from the person's words to the run's record, in a chat session.

This tests :class:`~smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_fields.InterviewFieldsMixin`:
an address that the LLM sorts into its parts, and a date and time read in the step's time zone. The LLM is faked: its
reply is the JSON that each test sets, so the tests check what Smarter does with the reply, not what the model writes.
"""

import json
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.utils import timezone

from smarter.apps.interview.formats.addresses import NOT_AN_ADDRESS_TEXT
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness import (
    completions as completions_module,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_fields import (
    save_field_value,
    words_as_saved,
)
from smarter.apps.provider.tests.test_interview_modes import InterviewModesTestBase
from smarter.lib.openai.messages import reply

ADDRESS = {
    "line1": "100 Main St",
    "line2": "Unit 4",
    "city": "Vancouver",
    "region": "BC",
    "postal_code": "V6B 1A1",
    "country": "ca",
}
"""The parts into which the fake LLM sorts the address.

Its country is in lower case, which Smarter capitalizes.
"""

ADDRESS_WORDS = "100 Main St, Unit 4, Vancouver BC V6B 1A1"
"""The address as the person writes it."""


def next_year() -> int:
    """The year after this one, in which every delivery time of these tests is still to come."""
    return timezone.now().year + 1


class TestInterviewFields(InterviewModesTestBase):
    """Test a booking with an address, a date and time in the future, and a date and time that may be skipped."""

    def sorted_as(self, parts: dict[str, str]):
        """A fake of the LLM, which sorts any address into these parts."""
        return mock.patch.object(
            completions_module.openai.chat.completions, "create", return_value=reply([json.dumps(parts)])
        )

    def test_a_delivery_from_its_address_to_its_record(self):
        """Test the typed values of every field, in the notes, the run, the confirmation and the submitted record."""
        self.hold("delivery.yaml")
        year = next_year()
        with self.submit():
            _, turn = self.send("Hello")
            self.assertIn(
                "Answer with a postal address, with the street, the city and the country.", self.reply_text(turn)
            )
            with self.sorted_as(ADDRESS) as create:
                _, turn = self.send(ADDRESS_WORDS, picks=[], other=ADDRESS_WORDS)
            # the LLM reads the question and the address as JSON, and the instructions tell it that both are data.
            messages = create.call_args.kwargs["messages"]
            self.assertEqual(json.loads(messages[1]["content"])["answer"], ADDRESS_WORDS)
            self.assertIn(
                "in the time zone America/Toronto",
                self.reply_text(turn),
            )
            self.assertIn("The LLM sorted the address of step address into its parts", " ".join(self.notes()))
            run = self.session_run()
            self.assertEqual(run.values["address"]["country"], "CA")
            self.assertEqual(run.values["address"]["line2"], "Unit 4")
            _, turn = self.send("tomorrow evening", picks=[], other="tomorrow evening")
            self.assertTrue(self.reply_text(turn).startswith("Please answer with a date and time"))
            _, turn = self.send("2020-01-01 10:00", picks=[], other="2020-01-01 10:00")
            self.assertTrue(
                self.reply_text(turn).startswith("Please answer with a date and time that is still to come.")
            )
            when = f"{year}-12-24 18:30"
            self.send(when, picks=[], other=when)
            _, turn = self.send("skip", picks=[], other="skip")
            self.assertIn(f"When should they arrive? {when}", self.reply_text(turn))
            self.send("Confirm", picks=[1])
        record = self.submitted[0]
        answers = {answer["step"]: answer for answer in record["answers"]}
        self.assertEqual(answers["address"]["other"], ADDRESS_WORDS)
        self.assertEqual(answers["address"]["value"], ADDRESS | {"country": "CA"})
        # The value is the moment with its offset from UTC, which Toronto's rules decide for that date.
        expected = datetime(year, 12, 24, 18, 30, tzinfo=ZoneInfo("America/Toronto"))
        self.assertEqual(answers["when"]["value"], expected.isoformat())
        self.assertIsNone(answers["card"]["value"])
        self.assertNotIn("card", self.session_run().values)

    def test_an_address_without_a_city(self):
        """Test an address that lacks a city and a country: the person is asked for both, and nothing is kept."""
        self.hold("delivery.yaml")
        with self.submit():
            self.send("Hello")
            with self.sorted_as({"line1": "100 Main St"}):
                _, turn = self.send("100 Main St", picks=[], other="100 Main St")
            text = self.reply_text(turn)
            self.assertTrue(text.startswith("Please add the city. Please add the country. Then send the whole address"))
            self.assertIn("Where should we deliver the flowers?", text)
            with self.sorted_as({}):
                _, turn = self.send("purple", picks=[], other="purple")
            self.assertTrue(self.reply_text(turn).startswith(NOT_AN_ADDRESS_TEXT))
            with mock.patch.object(completions_module.openai.chat.completions, "create", return_value=reply(["no"])):
                _, turn = self.send("somewhere", picks=[], other="somewhere")
            self.assertTrue(self.reply_text(turn).startswith(NOT_AN_ADDRESS_TEXT))
            self.assertIn("The LLM found no address in the answer to step address", " ".join(self.notes()))
        self.assertEqual(self.session_run().values, {})
        self.assertEqual(self.session_run().current_step, "address")

    def test_a_time_an_hour_away(self):
        """Test a time an hour from now, in the step's time zone, which is still to come."""
        self.hold("delivery.yaml")
        # an hour from now, on the clocks of Toronto, written as the person would write it.
        soon = timezone.now().astimezone(ZoneInfo("America/Toronto")) + timedelta(hours=1)
        words = soon.strftime("%Y-%m-%d %H:%M")
        with self.submit():
            self.send("Hello")
            with self.sorted_as(ADDRESS):
                self.send(ADDRESS_WORDS, picks=[], other=ADDRESS_WORDS)
            _, turn = self.send(words, picks=[], other=words)
        self.assertIn("When should the card say that they were sent?", self.reply_text(turn))

    def test_words_as_saved(self):
        """Test that an answer redacted by a Guardrail is read as the redacted message."""
        self.assertEqual(words_as_saved("100 Main St", "I live at 100 Main St"), "100 Main St")
        self.assertEqual(words_as_saved("100 Main St", "I live at [REDACTED]"), "I live at [REDACTED]")
        self.assertEqual(words_as_saved("", "skip"), "")

    def test_save_field_value(self):
        """Test that a value is kept, replaced, and forgotten when the field is answered again without one."""
        self.hold("delivery.yaml")
        self.send("Hello")
        run = self.session_run()
        save_field_value(run, "when", "2027-01-01T10:00:00+00:00")
        save_field_value(run, "when", "2027-01-02T10:00:00+00:00")
        self.assertEqual(self.session_run().values, {"when": "2027-01-02T10:00:00+00:00"})
        save_field_value(run, "card", None)
        save_field_value(run, "when", None)
        self.assertEqual(self.session_run().values, {})
