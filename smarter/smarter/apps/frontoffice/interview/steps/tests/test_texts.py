"""Test the text of the message that shows a step: :mod:`smarter.apps.frontoffice.interview.steps.texts`."""

from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.steps import (
    format_hint,
    step_text,
)
from smarter.apps.frontoffice.interview.steps.tests.helpers import StepsTestBase
from smarter.apps.frontoffice.interview.tests.helpers import interview_of


class TestTexts(StepsTestBase):
    """Test the text for a chat that shows questions and for any other, and the fields' hints."""

    def test_text_for_a_chat_that_shows_questions(self):
        self.assertEqual(step_text(self.step("topics"), shown=True), "What would you like to learn?")

    def test_text_for_any_other_chat(self):
        self.assertIn("1. Python\n2. Databases", step_text(self.step("topics"), shown=False))
        self.assertIn("both or neither", step_text(self.step("style"), shown=False))
        self.assertIn("from 1 to 5", step_text(self.step("experience"), shown=False))
        self.assertIn("continue", step_text(self.step("welcome"), shown=False))
        self.assertEqual(step_text(self.step("projects"), shown=False), "What have you built?")

    def test_address_and_datetime_fields(self):
        """An address asks for its parts, and a date and time names the time zone in which Smarter reads it."""
        delivery = interview_of("delivery.yaml")
        self.assertEqual(
            step_text(step_named(delivery, "address"), True),
            "Where should we deliver the flowers?\n\nAnswer with a postal address, with the street, the city and the "
            "country.",
        )
        self.assertEqual(
            format_hint(step_named(delivery, "when")),
            "a date and time, as year-month-day hour:minute, in the time zone America/Toronto",
        )
        self.assertEqual(
            step_text(step_named(delivery, "card"), True),
            "When should the card say that they were sent?\n\nAnswer with a date and time, as year-month-day "
            "hour:minute, in the time zone UTC. Say skip to skip it.",
        )
