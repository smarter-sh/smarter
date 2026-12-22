"""Test a datetime field's answer, read in the step's time zone: :mod:`smarter.apps.frontoffice.interview.formats.datetimes`."""

from datetime import datetime, timezone
from unittest import mock

from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.formats import datetimes
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
"""The moment at which the tests run: noon UTC on December 21, 2026, which is 07:00 in Toronto."""


class TestDatetimes(SmarterTestBase):
    """Test the format, the time zones, and a time that must be still to come."""

    def setUp(self):
        super().setUp()
        interview = interview_of("delivery.yaml")
        # when: America/Toronto, and future. card: no time zone, so UTC, and any time.
        self.when = step_named(interview, "when")
        self.card = step_named(interview, "card")
        patcher = mock.patch.object(datetimes.timezone, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_zones(self):
        self.assertEqual(datetimes.zone_of(self.when).key, "America/Toronto")
        self.assertEqual(datetimes.zone_of(self.card).key, "UTC")

    def test_values(self):
        """Test that the same words name a different moment in each step's time zone, with a space or a T."""
        self.assertEqual(datetimes.datetime_value(self.when, "2026-12-24 18:30"), "2026-12-24T18:30:00-05:00")
        self.assertEqual(datetimes.datetime_value(self.when, " 2026-07-01T09:05 "), "2026-07-01T09:05:00-04:00")
        self.assertEqual(datetimes.datetime_value(self.card, "2026-12-24 18:30"), "2026-12-24T18:30:00+00:00")
        self.assertEqual(datetimes.datetime_value(self.card, "tomorrow"), "")

    def test_answers_that_are_not_a_date_and_time(self):
        for text in (
            "tomorrow",
            "2026-12-24",
            "24/12/2026 18:30",
            "2026-12-24 6:30pm",
            "2026-02-30 10:00",
            "2026-12-24 25:00",
        ):
            with self.subTest(text=text):
                self.assertIsNone(datetimes.moment_of(self.card, text))
                self.assertTrue(
                    datetimes.datetime_error(self.card, text).startswith("Please answer with a date and time, as")
                )

    def test_future(self):
        """Test that a step with future refuses a time that has passed, in its own time zone."""
        # 06:59 in Toronto has passed, and 07:01 is still to come.
        self.assertEqual(
            datetimes.datetime_error(self.when, "2026-12-21 06:59"),
            "Please answer with a date and time that is still to come.",
        )
        self.assertEqual(datetimes.datetime_error(self.when, "2026-12-21 07:01"), "")
        # a step without future takes any time.
        self.assertEqual(datetimes.datetime_error(self.card, "2020-01-01 00:00"), "")
