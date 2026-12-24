"""Test the Celery Beat task that emails the month-end usage report, :mod:`smarter.apps.backoffice.proxy.tasks.reports.month_end`."""

from datetime import datetime
from datetime import timezone as dt_timezone
from unittest.mock import patch

from smarter.apps.backoffice.proxy.reports.month_end_delivery import (
    MonthEndDelivery,
    MonthEndOutcome,
)
from smarter.apps.backoffice.proxy.tasks.reports import month_end
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.workers.celerybeat import app as beat_app

from .base_classes import MONTH_END_MONTH


class TestSendMonthEndReports(SmarterTestBase):
    """On the 1st of each month, the task emails the previous month's report to every active list."""

    def test_the_previous_month(self):
        deliveries = [
            MonthEndDelivery("test_month_end_a", MonthEndOutcome.SENT, 2),
            MonthEndDelivery("test_month_end_b", MonthEndOutcome.ALREADY_SENT, 1),
            MonthEndDelivery("test_month_end_c", MonthEndOutcome.NOT_SENT, 1),
        ]
        now = datetime(2025, 4, 1, 6, tzinfo=dt_timezone.utc)
        with (
            patch.object(month_end.timezone, "now", return_value=now),
            patch.object(month_end, "deliver_month_end_reports", return_value=deliveries) as deliver,
        ):
            sent = month_end.send_month_end_reports()
        deliver.assert_called_once_with(MONTH_END_MONTH)
        self.assertEqual(sent, 1)

    def test_beat_schedule(self):
        """Beat sends it at 06:00 UTC on the 1st of each month, to the operational queue."""
        entry = beat_app.conf.beat_schedule["send-proxy-month-end-reports"]
        self.assertEqual(entry["task"], month_end.send_month_end_reports.name)
        schedule = entry["schedule"]
        self.assertEqual(schedule.day_of_month, {1})
        self.assertEqual(schedule.hour, {6})
        self.assertEqual(schedule.minute, {0})
