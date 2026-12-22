"""Test the checks of a field step's answer: :mod:`smarter.apps.frontoffice.interview.modes.fields`."""

from smarter.apps.frontoffice.interview.modes import (
    field_error,
    is_skipped,
)
from smarter.apps.frontoffice.interview.modes.tests.helpers import ModesTestBase


class TestFields(ModesTestBase):
    """Test each format's check, and skipping a field that isn't required."""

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
