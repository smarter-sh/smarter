"""Test the Proxies' month-end usage report, :mod:`smarter.apps.backoffice.proxy.reports.month_end`."""

from datetime import date

from smarter.apps.backoffice.proxy.reports.month_end import (
    ALL_ACCOUNTS,
    build_month_end_report,
    format_cost,
    format_count,
    last_day_of_month,
    parse_month,
    previous_month,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

from .base_classes import MONTH_END_KEY_NAME, MONTH_END_MONTH, MonthEndTestBase


class TestMonths(SmarterTestBase):
    """The month that a report sent today is about, a month's last day, and a month as YYYY-MM."""

    def test_previous_month(self):
        self.assertEqual(previous_month(date(2026, 12, 1)), date(2026, 11, 1))
        self.assertEqual(previous_month(date(2026, 12, 31)), date(2026, 11, 1))
        self.assertEqual(previous_month(date(2027, 1, 1)), date(2026, 12, 1))
        self.assertEqual(previous_month(date(2025, 3, 1)), date(2025, 2, 1))

    def test_last_day_of_month(self):
        self.assertEqual(last_day_of_month(date(2025, 2, 1)), date(2025, 2, 28))
        self.assertEqual(last_day_of_month(date(2028, 2, 1)), date(2028, 2, 29))
        self.assertEqual(last_day_of_month(date(2026, 12, 1)), date(2026, 12, 31))

    def test_parse_month(self):
        self.assertEqual(parse_month("2026-11"), date(2026, 11, 1))
        self.assertEqual(parse_month(" 2025-03 "), date(2025, 3, 1))
        for text in ("2026-13", "2026/11", "november", ""):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_month(text)


class TestFormats(SmarterTestBase):
    """Counts and costs as the PDF and the email print them."""

    def test_format_count(self):
        self.assertEqual(format_count(0), "0")
        self.assertEqual(format_count(1234567), "1,234,567")

    def test_format_cost(self):
        self.assertEqual(format_cost(0), "$0.00")
        self.assertEqual(format_cost(0.0042), "$0.0042")
        self.assertEqual(format_cost(1234.5), "$1,234.50")


class TestMonthEndReport(MonthEndTestBase):
    """One month of every Proxy's usage, of the whole platform or of one account."""

    def test_the_whole_platform(self):
        """Every account's requests of the month, and none of the months before or after."""
        report = build_month_end_report(MONTH_END_MONTH, None)
        self.assertEqual((report.month, report.end), (date(2025, 3, 1), date(2025, 3, 31)))
        self.assertEqual(report.title, "Proxy usage, March 2025")
        self.assertIsNone(report.account_id)
        self.assertEqual(report.account_name, ALL_ACCOUNTS)
        self.assertEqual(report.totals.requests, 4)
        self.assertEqual(report.totals.errors, 1)
        self.assertEqual(report.totals.total_tokens, 6200)
        self.assertAlmostEqual(report.totals.cost, 0.62)
        self.assertEqual([proxy.name for proxy in report.proxies], ["test_month_end"])
        self.assertEqual(report.proxies[0].provider, self.provider.name)
        self.assertEqual(len(report.days), 31)
        self.assertEqual(report.days[0].requests, 1)
        self.assertEqual(report.days[30].errors, 1)
        account_ids = [account.account_id for account in report.accounts]
        self.assertEqual(account_ids, [self.other_account.pk, self.account.pk])  # type: ignore[attr-defined]
        self.assertEqual(report.users[0].username, self.other_user.username)
        key_ids = {api_key.key_id for api_key in report.api_keys}
        self.assertEqual(key_ids, {str(self.month_end_api_key.key_id), None})
        keys = {api_key.key_id: api_key for api_key in report.api_keys}
        self.assertEqual(keys[str(self.month_end_api_key.key_id)].name, MONTH_END_KEY_NAME)
        self.assertEqual(keys[str(self.month_end_api_key.key_id)].total_tokens, 1000)
        self.assertEqual([llm_model.model for llm_model in report.models], ["gpt-6-sol", "gpt-6-luna"])
        self.assertEqual([(status.status, status.requests) for status in report.statuses], [(500, 1)])
        self.assertNotIn("paths", report.to_json())

    def test_proxies(self):
        """Each Proxy's requests and errors, from its journal entries, beside its tokens and cost, from its charges."""
        report = build_month_end_report(MONTH_END_MONTH, None)
        proxy = report.proxies[0]
        self.assertEqual(proxy.proxy_id, self.month_end_proxy.pk)
        self.assertEqual((proxy.requests, proxy.errors), (4, 1))
        self.assertEqual(proxy.total_tokens, 6200)
        self.assertAlmostEqual(proxy.cost, 0.62)

    def test_one_account(self):
        """An account's own report has only its requests, and no breakdown by account."""
        report = build_month_end_report(MONTH_END_MONTH, self.account)
        self.assertEqual(report.account_id, self.account.pk)
        self.assertEqual(report.account_name, self.account.company_name)
        self.assertEqual(report.totals.requests, 3)
        self.assertEqual(report.totals.total_tokens, 1200)
        self.assertEqual(report.accounts, [])
        self.assertEqual(report.totals.errors, 1)
        usernames = {user.username for user in report.users}
        self.assertEqual(usernames, {self.staff_user.username, self.non_admin_user.username})
        self.assertEqual([proxy.total_tokens for proxy in report.proxies], [1200])

    def test_a_month_without_requests(self):
        report = build_month_end_report(date(2025, 1, 1), None)
        self.assertEqual(report.totals.requests, 0)
        self.assertEqual(report.proxies, [])
        self.assertEqual(len(report.days), 31)
        self.assertEqual(report.statuses, [])
