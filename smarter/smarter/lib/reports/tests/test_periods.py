"""Test the periods of a usage report, :mod:`smarter.lib.reports.periods`."""

from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from smarter.lib.reports.periods import (
    MAX_PERIODS,
    UsageQueryError,
    as_date,
    next_period_start,
    period_start,
    period_starts,
    previous_period_start,
    range_bounds,
    report_range,
    today_utc,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestPeriods(SmarterTestBase):
    """The periods of a report: days, Monday weeks, months and years, in UTC."""

    def test_period_start(self):
        wednesday = date(2026, 12, 9)
        self.assertEqual(period_start("day", wednesday), wednesday)
        self.assertEqual(period_start("week", wednesday), date(2026, 12, 7))
        self.assertEqual(period_start("month", wednesday), date(2026, 12, 1))
        self.assertEqual(period_start("year", wednesday), date(2026, 1, 1))

    def test_next_and_previous_periods(self):
        self.assertEqual(next_period_start("day", date(2026, 12, 31)), date(2027, 1, 1))
        self.assertEqual(next_period_start("week", date(2026, 12, 28)), date(2027, 1, 4))
        self.assertEqual(next_period_start("month", date(2026, 12, 1)), date(2027, 1, 1))
        self.assertEqual(next_period_start("month", date(2026, 6, 1)), date(2026, 7, 1))
        self.assertEqual(next_period_start("year", date(2026, 1, 1)), date(2027, 1, 1))
        self.assertEqual(previous_period_start("day", date(2027, 1, 1)), date(2026, 12, 31))
        self.assertEqual(previous_period_start("week", date(2027, 1, 4)), date(2026, 12, 28))
        self.assertEqual(previous_period_start("month", date(2027, 1, 1)), date(2026, 12, 1))
        self.assertEqual(previous_period_start("month", date(2026, 7, 1)), date(2026, 6, 1))
        self.assertEqual(previous_period_start("year", date(2027, 1, 1)), date(2026, 1, 1))

    def test_period_starts(self):
        """Every period that the range touches, including partial ones at either end."""
        starts = period_starts("month", date(2026, 10, 15), date(2026, 12, 2))
        self.assertEqual(starts, [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)])
        last_day = date(2026, 1, 1) + timedelta(MAX_PERIODS - 1)
        self.assertEqual(len(period_starts("day", date(2026, 1, 1), last_day)), MAX_PERIODS)

    def test_too_many_periods(self):
        with self.assertRaises(UsageQueryError):
            period_starts("day", date(2020, 1, 1), date(2026, 1, 1))

    def test_report_range(self):
        """By default, the last 30 days, 12 weeks, 12 months or 5 years, to today."""
        today = date(2026, 12, 9)
        self.assertEqual(report_range("day", None, None, today), (date(2026, 11, 10), today))
        self.assertEqual(report_range("week", None, None, today), (date(2026, 9, 21), today))
        self.assertEqual(report_range("month", None, None, today), (date(2026, 1, 1), today))
        self.assertEqual(report_range("year", None, None, today), (date(2022, 1, 1), today))
        asked = report_range("day", date(2026, 6, 1), date(2026, 6, 30), today)
        self.assertEqual(asked, (date(2026, 6, 1), date(2026, 6, 30)))

    def test_report_range_ends_before_it_starts(self):
        with self.assertRaises(UsageQueryError):
            report_range("day", date(2026, 7, 1), date(2026, 6, 30), date(2026, 12, 9))

    def test_today_utc(self):
        """Late in the evening west of UTC, it is already tomorrow in UTC."""
        evening = datetime(2026, 12, 9, 22, 0, tzinfo=ZoneInfo("America/Vancouver"))
        with patch("smarter.lib.reports.periods.timezone.now", return_value=evening):
            self.assertEqual(today_utc(), date(2026, 12, 10))

    def test_range_bounds(self):
        first, after_last = range_bounds(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(first, datetime(2026, 12, 1, tzinfo=dt_timezone.utc))
        self.assertEqual(after_last, datetime(2027, 1, 1, tzinfo=dt_timezone.utc))

    def test_as_date(self):
        """A database may give a date, a naive datetime or an aware one."""
        self.assertEqual(as_date(date(2026, 12, 9)), date(2026, 12, 9))
        self.assertEqual(as_date(datetime(2026, 12, 9, 23, 0)), date(2026, 12, 9))
        evening = datetime(2026, 12, 9, 22, 0, tzinfo=ZoneInfo("America/Vancouver"))
        self.assertEqual(as_date(evening), date(2026, 12, 10))
