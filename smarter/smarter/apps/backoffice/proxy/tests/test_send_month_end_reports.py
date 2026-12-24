"""Test the send_month_end_reports management command."""

from datetime import datetime
from datetime import timezone as dt_timezone
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError

from smarter.apps.backoffice.proxy.management.commands import send_month_end_reports
from smarter.apps.core.infrastructure.services import (
    InMemoryEmailService,
    configure_email,
)

from .base_classes import MONTH_END_MONTH, MonthEndTestBase


class TestSendMonthEndReports(MonthEndTestBase):
    """The command emails a month's report to the lists, and says what became of each."""

    def run_command(self, *args: str) -> str:
        """Run the command, and return what it wrote."""
        stdout = StringIO()
        call_command("send_month_end_reports", *args, stdout=stdout, stderr=StringIO())
        return stdout.getvalue()

    def test_a_month_and_a_list(self):
        platform = self.distribution_list("command")
        output = self.run_command("--month", "2025-03", "--list", str(platform.name))
        self.assertIn(
            "test_month_end_command: sent (2 recipients) proxy-usage-2025-03-test_month_end_command.pdf", output
        )
        self.assertEqual(len(self.email.outbox), 1)
        output = self.run_command("--month", "2025-03", "--list", str(platform.name))
        self.assertIn("test_month_end_command: already sent", output)
        output = self.run_command("--month", "2025-03", "--list", str(platform.name), "--force")
        self.assertIn("test_month_end_command: sent", output)
        self.assertEqual(len(self.email.outbox), 2)

    def test_dry_run(self):
        platform = self.distribution_list("command_dry")
        output = self.run_command("--month", "2025-03", "--list", str(platform.name), "--dry-run")
        self.assertIn("test_month_end_command_dry: dry run", output)
        self.assertEqual(self.email.outbox, [])

    def test_the_month_that_just_ended(self):
        """Without --month, the report is the previous month's."""
        platform = self.distribution_list("command_default")
        now = datetime(2025, 4, 1, 6, tzinfo=dt_timezone.utc)
        with patch.object(send_month_end_reports.timezone, "now", return_value=now):
            self.run_command("--list", str(platform.name))
        platform.refresh_from_db()
        self.assertEqual(platform.last_sent_month, MONTH_END_MONTH)

    def test_a_bad_month(self):
        with self.assertRaises(CommandError):
            self.run_command("--month", "March")

    def test_no_such_list(self):
        with self.assertRaises(SystemExit):
            self.run_command("--month", "2025-03", "--list", "test_month_end_no_such_list")

    def test_email_fails(self):
        """The command fails when a list could not receive its report."""
        platform = self.distribution_list("command_fails")
        configure_email(lambda: InMemoryEmailService(ready=False))
        self.addCleanup(configure_email, lambda: self.email)
        with self.assertRaises(SystemExit):
            self.run_command("--month", "2025-03", "--list", str(platform.name))
        platform.refresh_from_db()
        self.assertIsNone(platform.last_sent_month)

    def test_no_lists(self):
        with patch.object(send_month_end_reports, "deliver_month_end_reports", return_value=[]):
            output = self.run_command("--month", "2025-03")
        self.assertIn("There are no active Proxy report distribution lists.", output)
