"""Test emailing the month-end usage report, :mod:`smarter.apps.backoffice.proxy.reports.month_end_delivery`."""

from datetime import date
from unittest.mock import patch

from smarter.apps.backoffice.proxy.models import ProxyReportDistributionList
from smarter.apps.backoffice.proxy.reports import month_end_delivery
from smarter.apps.core.infrastructure.services import (
    InMemoryEmailService,
    configure_email,
)

from .base_classes import MONTH_END_MONTH, MonthEndTestBase


class TestDeliverMonthEndReports(MonthEndTestBase):
    """Each list receives its report, once, as one PDF."""

    def test_send(self):
        """A list without an account receives the whole platform's report, and remembers the month."""
        platform = self.distribution_list("platform")
        deliveries = month_end_delivery.deliver_month_end_reports(MONTH_END_MONTH, name=platform.name)
        self.assertEqual(len(deliveries), 1)
        delivery = deliveries[0]
        self.assertEqual(delivery.outcome, month_end_delivery.MonthEndOutcome.SENT)
        self.assertEqual(delivery.recipients, 2)
        self.assertEqual(delivery.filename, "proxy-usage-2025-03-test_month_end_platform.pdf")
        self.assertEqual(len(self.email.outbox), 1)
        sent = self.email.outbox[0]
        self.assertEqual(sent.recipients, ["ann@example.com", "bob@example.com"])
        self.assertEqual(sent.bcc, [])
        self.assertIn("Proxy usage, March 2025: All accounts", sent.subject)
        self.assertIn("proxy-usage-2025-03-test_month_end_platform.pdf", sent.body)
        self.assertEqual(len(sent.attachments), 1)
        attachment = sent.attachments[0]
        self.assertEqual(attachment.content_type, month_end_delivery.PDF_CONTENT_TYPE)
        self.assertTrue(attachment.content.startswith(b"%PDF-"))
        platform.refresh_from_db()
        self.assertEqual(platform.last_sent_month, MONTH_END_MONTH)

    def test_once_a_month(self):
        """A list that received the month's report is skipped, unless it is forced."""
        platform = self.distribution_list("once", last_sent_month=MONTH_END_MONTH)
        deliveries = month_end_delivery.deliver_month_end_reports(MONTH_END_MONTH, name=platform.name)
        self.assertEqual(deliveries[0].outcome, month_end_delivery.MonthEndOutcome.ALREADY_SENT)
        self.assertEqual(self.email.outbox, [])
        deliveries = month_end_delivery.deliver_month_end_reports(MONTH_END_MONTH, name=platform.name, force=True)
        self.assertEqual(deliveries[0].outcome, month_end_delivery.MonthEndOutcome.SENT)
        self.assertEqual(len(self.email.outbox), 1)

    def test_dry_run(self):
        """A dry run builds the report, but sends nothing, and remembers nothing."""
        platform = self.distribution_list("dry")
        with patch.object(month_end_delivery, "build_package", wraps=month_end_delivery.build_package) as build:
            deliveries = month_end_delivery.deliver_month_end_reports(MONTH_END_MONTH, name=platform.name, dry_run=True)
        self.assertEqual(deliveries[0].outcome, month_end_delivery.MonthEndOutcome.DRY_RUN)
        build.assert_called_once()
        self.assertEqual(self.email.outbox, [])
        platform.refresh_from_db()
        self.assertIsNone(platform.last_sent_month)

    def test_no_recipients(self):
        """A list without recipients, saved without the admin's validation, receives nothing."""
        empty = self.distribution_list("empty", recipients=" ")
        deliveries = month_end_delivery.deliver_month_end_reports(MONTH_END_MONTH, name=empty.name)
        self.assertEqual(deliveries[0].outcome, month_end_delivery.MonthEndOutcome.NO_RECIPIENTS)
        self.assertEqual(self.email.outbox, [])

    def test_email_fails(self):
        """A list whose email fails is not marked as sent, so it receives the report the next time."""
        platform = self.distribution_list("fails")
        configure_email(lambda: InMemoryEmailService(ready=False))
        self.addCleanup(configure_email, lambda: self.email)
        deliveries = month_end_delivery.deliver_month_end_reports(MONTH_END_MONTH, name=platform.name)
        self.assertEqual(deliveries[0].outcome, month_end_delivery.MonthEndOutcome.NOT_SENT)
        platform.refresh_from_db()
        self.assertIsNone(platform.last_sent_month)

    def test_every_active_list(self):
        """Every active list receives the report of its account, each built once, only for the lists that need it."""
        first = self.distribution_list("account_a", account=self.account)
        second = self.distribution_list("account_b", account=self.account, recipients="cy@example.com")
        self.distribution_list("inactive", is_active=False)
        self.distribution_list("done", last_sent_month=MONTH_END_MONTH)
        with patch.object(month_end_delivery, "build_package", wraps=month_end_delivery.build_package) as build:
            deliveries = month_end_delivery.deliver_month_end_reports(MONTH_END_MONTH)
        mine = [delivery for delivery in deliveries if delivery.list_name.startswith("test_month_end")]
        outcomes = {delivery.list_name: delivery.outcome for delivery in mine}
        self.assertEqual(
            outcomes,
            {
                first.name: month_end_delivery.MonthEndOutcome.SENT,
                second.name: month_end_delivery.MonthEndOutcome.SENT,
                "test_month_end_done": month_end_delivery.MonthEndOutcome.ALREADY_SENT,
            },
        )
        # once for the account, whose two lists share it; other lists of the platform, e.g. smarter-admin, may add theirs.
        account_builds = [call for call in build.call_args_list if call.args == (MONTH_END_MONTH, first.account)]
        self.assertEqual(len(account_builds), 1)
        account_emails = [sent for sent in self.email.outbox if str(self.account.company_name) in sent.subject]
        self.assertEqual(len(account_emails), 2)

    def test_a_named_list(self):
        """A list named is chosen even if it is inactive; a name of no list is an error."""
        inactive = self.distribution_list("named", is_active=False)
        self.assertEqual(list(month_end_delivery.distribution_lists(inactive.name)), [inactive])
        with self.assertRaises(ProxyReportDistributionList.DoesNotExist):
            month_end_delivery.distribution_lists("test_month_end_no_such_list")

    def test_attachment_filename(self):
        distribution_list = ProxyReportDistributionList(name="Finance & Ops", recipients="ann@example.com")
        self.assertEqual(
            month_end_delivery.attachment_filename(distribution_list, date(2026, 11, 1)),
            "proxy-usage-2026-11-finance-ops.pdf",
        )
        distribution_list.name = "!!!"
        self.assertEqual(
            month_end_delivery.attachment_filename(distribution_list, date(2026, 11, 1)),
            "proxy-usage-2026-11-report.pdf",
        )
