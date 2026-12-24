"""Test what a field's validator said, and the suggestions that a person picks: :mod:`smarter.apps.frontoffice.interview.modes.validations`."""

import json
from unittest import mock

from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.formats.addresses import InterviewAddress
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    MAX_SUGGESTIONS,
    SUGGESTIONS_KEY,
    InterviewValidation,
    invalid_text,
    json_of,
    picked_suggestion,
    save_suggestions,
    suggestions_text,
    validation_arguments,
    validation_of,
    value_text,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

GEOCODED: SmarterDictType = {
    "line1": "100 Main Street",
    "city": "Toronto",
    "region": "ON",
    "postal_code": "M5V 1A1",
    "country": "CA",
}
"""An address as a geocoder finds it."""


class TestValidations(SmarterTestBase):
    """Test each status of a validator's result, for an address field and a text field, and the suggestions."""

    def setUp(self):
        super().setUp()
        interview = interview_of("validated_delivery.yaml")
        self.address = step_named(interview, "address")
        self.code = step_named(interview, "code")

    def test_arguments(self):
        """Test that the tool receives the step, its question, the person's words and the typed value."""
        self.assertEqual(
            validation_arguments(self.address, "100 Main St, Toronto", GEOCODED),
            {
                "step": "address",
                "question": "Where should we deliver the flowers?",
                "answer": "100 Main St, Toronto",
                "value": GEOCODED,
            },
        )

    def test_valid(self):
        """Test a valid result, with and without a value, for an address and for text."""
        self.assertEqual(validation_of(self.address, '{"status": "valid"}'), InterviewValidation(status="valid"))
        geocoded = validation_of(self.address, json.dumps({"status": "valid", "value": GEOCODED}))
        self.assertEqual((geocoded.status, geocoded.value), ("valid", InterviewAddress(**GEOCODED)))
        code = validation_of(self.code, '{"status": "valid", "value": " GIFT-1 "}')
        self.assertEqual(code.value, "GIFT-1")

    def test_invalid(self):
        """Test a refusal, with and without its reason."""
        refused = validation_of(self.code, '{"status": "invalid", "reason": " That code has expired. "}')
        self.assertEqual(invalid_text(refused), "That answer wasn't accepted: That code has expired.")
        bare = validation_of(self.code, '{"status": "invalid", "reason": 4}')
        self.assertEqual(invalid_text(bare), "That answer wasn't accepted. Please check it, and send it again.")

    def test_suggestions(self):
        """Test suggestions, numbered, and cut to the most that one digit can pick."""
        other = {"line1": "100 Main Avenue", "city": "Toronto", "country": "CA"}
        result = validation_of(self.address, json.dumps({"status": "suggestions", "suggestions": [GEOCODED, other]}))
        self.assertEqual(result.status, "suggestions")
        self.assertEqual(
            suggestions_text(result.suggestions),
            "Did you mean one of these? Reply with its number, or send another answer.\n\n"
            "1. 100 Main Street, Toronto, ON, M5V 1A1, CA\n"
            "2. 100 Main Avenue, Toronto, CA",
        )
        many = validation_of(self.code, json.dumps({"status": "suggestions", "suggestions": ["A"] * 12}))
        self.assertEqual(len(many.suggestions), MAX_SUGGESTIONS)

    def test_failures(self):
        """Test the results that Smarter can't read, which fail the validation, with what failed."""
        cases = {
            "not json": "its result isn't JSON",
            "[1]": "its result isn't a JSON object",
            '{"status": "ok"}': "its status isn't valid, invalid or suggestions",
            '{"status": "valid", "value": "100 Main St"}': "its value doesn't fit the field",
            '{"status": "valid", "value": {"line1": "100 Main St"}}': "its value doesn't fit the field",
            '{"status": "valid", "value": {"street": "100 Main St"}}': "its value doesn't fit the field",
            '{"status": "suggestions", "suggestions": []}': "its suggestions aren't a list of values",
            '{"status": "suggestions", "suggestions": [{"line1": "1 A St"}]}': "a suggestion doesn't fit the field",
        }
        for result, reason in cases.items():
            with self.subTest(result=result):
                validation = validation_of(self.address, result)
                self.assertEqual(validation.status, "failed")
                self.assertTrue(validation.reason.startswith(reason), validation.reason)
        self.assertEqual(validation_of(self.code, '{"status": "valid", "value": " "}').status, "failed")

    def test_values_as_text_and_json(self):
        """Test a value as the person reads it, and as the run keeps it."""
        address = InterviewAddress(**GEOCODED)
        self.assertEqual(value_text(address), "100 Main Street, Toronto, ON, M5V 1A1, CA")
        self.assertEqual(value_text("GIFT-1"), "GIFT-1")
        self.assertEqual(json_of(address), address.model_dump(mode="json"))
        self.assertEqual(json_of("GIFT-1"), "GIFT-1")

    def test_picking_a_suggestion(self):
        """Test that suggestions are kept by step, picked by number, and forgotten."""
        run = InterviewSession(values={"code": "GIFT-1"})
        with mock.patch.object(InterviewSession, "save") as save:
            save_suggestions(run, "address", [InterviewAddress(**GEOCODED), "not kept as an address"])
            self.assertEqual(run.values[SUGGESTIONS_KEY]["address"][0], json_of(InterviewAddress(**GEOCODED)))
            self.assertEqual(picked_suggestion(run, self.address, " 2. "), "not kept as an address")
            self.assertEqual(picked_suggestion(run, self.address, "1"), json_of(InterviewAddress(**GEOCODED)))
            for words in ("0", "3", "two", "", "-1"):
                with self.subTest(words=words):
                    self.assertIsNone(picked_suggestion(run, self.address, words))
            self.assertIsNone(picked_suggestion(run, self.code, "1"))
            save_suggestions(run, "address", [])
            self.assertEqual(run.values, {"code": "GIFT-1"})
            calls = save.call_count
            # forgetting suggestions that don't wait saves nothing.
            save_suggestions(run, "address", [])
            self.assertEqual(save.call_count, calls)
        run.values = {SUGGESTIONS_KEY: "broken"}
        self.assertIsNone(picked_suggestion(run, self.address, "1"))
