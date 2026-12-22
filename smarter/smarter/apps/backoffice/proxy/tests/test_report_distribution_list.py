"""Test :class:`~smarter.apps.backoffice.proxy.models.ProxyReportDistributionList`, the month-end report's email lists."""

from datetime import date
from unittest.mock import patch

from django.core.exceptions import ValidationError

from smarter.apps.backoffice.proxy.models import (
    ProxyReportDistributionList,
    report_distribution_list,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSplitRecipients(SmarterTestBase):
    """Addresses are separated by new lines, spaces, commas or semicolons, without blanks or repeats."""

    def test_separators(self):
        text = "ann@example.com\n\nbob@example.com, cy@example.com;dee@example.com  eve@example.com\n"
        self.assertEqual(
            report_distribution_list.split_recipients(text),
            ["ann@example.com", "bob@example.com", "cy@example.com", "dee@example.com", "eve@example.com"],
        )

    def test_repeats_and_blanks(self):
        self.assertEqual(
            report_distribution_list.split_recipients("Ann@example.com\nann@example.com"), ["Ann@example.com"]
        )
        self.assertEqual(report_distribution_list.split_recipients(" \n , "), [])


class TestProxyReportDistributionList(SmarterTestBase):
    """A list's recipients are validated, and it remembers the last month that it received."""

    def test_clean(self):
        valid = ProxyReportDistributionList(name="test_month_end_valid", recipients="ann@example.com, bob@example.com")
        valid.clean()
        self.assertEqual(valid.recipient_list, ["ann@example.com", "bob@example.com"])
        self.assertEqual(str(valid), "test_month_end_valid")

    def test_no_recipients(self):
        empty = ProxyReportDistributionList(name="test_month_end_empty", recipients="\n")
        with self.assertRaises(ValidationError) as context:
            empty.clean()
        self.assertIn("recipients", context.exception.message_dict)

    def test_invalid_address(self):
        invalid = ProxyReportDistributionList(name="test_month_end_invalid", recipients="ann@example.com\nnot-an-email")
        with self.assertRaises(ValidationError) as context:
            invalid.clean()
        self.assertIn("not-an-email", str(context.exception))
        self.assertNotIn("ann@example.com", str(context.exception))

    def test_was_sent(self):
        distribution_list = ProxyReportDistributionList(name="test_month_end_sent", recipients="ann@example.com")
        self.assertFalse(distribution_list.was_sent(date(2025, 3, 1)))
        distribution_list.last_sent_month = date(2025, 3, 1)
        self.assertTrue(distribution_list.was_sent(date(2025, 3, 1)))
        self.assertTrue(distribution_list.was_sent(date(2025, 2, 1)))
        self.assertFalse(distribution_list.was_sent(date(2025, 4, 1)))


class TestSeedAdminDistributionList(SmarterTestBase):
    """A new platform starts with one list, the whole platform's report to its admin; a platform with lists, with none."""

    def setUp(self):
        super().setUp()
        # a name of the test's own, so that it never meets the platform's own smarter-admin list.
        name_patcher = patch.object(report_distribution_list, "ADMIN_LIST_NAME", "test_month_end_admin")
        name_patcher.start()
        self.addCleanup(name_patcher.stop)
        self.addCleanup(ProxyReportDistributionList.objects.filter(name="test_month_end_admin").delete)

    def test_a_new_platform(self):
        with patch.object(ProxyReportDistributionList.objects, "exists", return_value=False):
            created = report_distribution_list.seed_admin_distribution_list("admin@example.com")
        assert created is not None
        self.assertEqual(created.name, "test_month_end_admin")
        self.assertIsNone(created.account)
        self.assertTrue(created.is_active)
        self.assertEqual(created.recipient_list, ["admin@example.com"])

    def test_a_platform_with_lists(self):
        """Once there is a list, nothing is created, so a list that a superuser changed or deleted stays so."""
        with patch.object(ProxyReportDistributionList.objects, "exists", return_value=True):
            self.assertIsNone(report_distribution_list.seed_admin_distribution_list("admin@example.com"))
        self.assertFalse(ProxyReportDistributionList.objects.filter(name="test_month_end_admin").exists())

    def test_an_invalid_address(self):
        with (
            patch.object(ProxyReportDistributionList.objects, "exists", return_value=False),
            self.assertRaises(ValidationError),
        ):
            report_distribution_list.seed_admin_distribution_list("not-an-email")
        self.assertFalse(ProxyReportDistributionList.objects.filter(name="test_month_end_admin").exists())
