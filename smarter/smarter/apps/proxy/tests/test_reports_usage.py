"""Test a Proxy's usage reports, :mod:`smarter.apps.proxy.reports.usage`."""

import uuid
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from typing import Optional

from smarter.apps.account.models import UserProfile
from smarter.apps.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.proxy.api.web.reports.usage_contract import (
    NO_API_KEY,
    ProxyUsageQuery,
)
from smarter.apps.proxy.models import Proxy, ProxyRequestRecord
from smarter.apps.proxy.reports.usage import (
    MAX_PERIODS,
    ProxyUsageQueryError,
    build_report,
    next_period_start,
    period_start,
    period_starts,
    previous_period_start,
    report_range,
    usage_scope,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

from .base_classes import ProxyTestBase

KEY_ID = uuid.UUID("6b1f9a52-1d1c-4c58-9b0e-1c1f2a3b4c5d")
"""The key id of the records that an API key sent."""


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
        with self.assertRaises(ProxyUsageQueryError):
            period_starts("day", date(2020, 1, 1), date(2026, 1, 1))
        self.assertEqual(
            len(period_starts("day", date(2026, 1, 1), date(2026, 1, 1) + timedelta(MAX_PERIODS - 1))), MAX_PERIODS
        )

    def test_report_range(self):
        """By default, the last 30 days, 12 weeks, 12 months or 5 years, to today."""
        today = date(2026, 12, 9)
        self.assertEqual(report_range(ProxyUsageQuery(granularity="day"), today), (date(2026, 11, 10), today))
        self.assertEqual(report_range(ProxyUsageQuery(granularity="week"), today), (date(2026, 9, 21), today))
        self.assertEqual(report_range(ProxyUsageQuery(granularity="month"), today), (date(2026, 1, 1), today))
        self.assertEqual(report_range(ProxyUsageQuery(granularity="year"), today), (date(2022, 1, 1), today))
        query = ProxyUsageQuery(start=date(2026, 6, 1), end=date(2026, 6, 30))
        self.assertEqual(report_range(query, today), (date(2026, 6, 1), date(2026, 6, 30)))
        with self.assertRaises(ProxyUsageQueryError):
            report_range(ProxyUsageQuery(start=date(2026, 7, 1), end=date(2026, 6, 30)), today)


class TestUsageReport(ProxyTestBase):
    """A Proxy's usage report: what each user may see, its filters, periods and breakdowns."""

    test_proxy: Proxy
    other_user: object
    other_account: object
    other_user_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_reports_usage")
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        # in the range of December 2026: the admin's request with the API key, the non-admin's two, one of which
        # failed, and the staff user's, then one of another account, then one in November, outside the range.
        cls.record(cls.user_profile, datetime(2026, 12, 1, 10), 1000, "0.10", key_id=KEY_ID)
        cls.record(cls.non_admin_user_profile, datetime(2026, 12, 1, 23, 59), 200, "0.02")
        cls.record(cls.non_admin_user_profile, datetime(2026, 12, 3, 0, 0), 0, "0", status=429)
        cls.record(cls.staff_user_profile, datetime(2026, 12, 8, 12), 300, "0.03")
        cls.record(cls.other_user_profile, datetime(2026, 12, 2, 12), 5000, "0.50")
        cls.record(cls.user_profile, datetime(2026, 11, 30, 23, 59), 7000, "0.70")

    @classmethod
    def tearDownClass(cls):
        ProxyRequestRecord.objects.filter(proxy=cls.test_proxy).delete()
        cls.test_proxy.delete()
        factory_account_teardown(user=cls.other_user, account=cls.other_account, user_profile=cls.other_user_profile)  # type: ignore[arg-type]
        super().tearDownClass()

    @classmethod
    def record(
        cls,
        user_profile: UserProfile,
        when: datetime,
        total_tokens: int,
        cost: str,
        status: int = 200,
        key_id: Optional[uuid.UUID] = None,
    ) -> None:
        """Record a request of the test Proxy, at a time in UTC."""
        record = ProxyRequestRecord.objects.create(
            proxy=cls.test_proxy,
            account_id=user_profile.account_id,  # type: ignore[attr-defined]
            user_profile=user_profile,
            username=user_profile.user.username,
            key_id=key_id,
            key_name="test_reports_key" if key_id else "",
            method="POST",
            path="chat/completions",
            status=status,
            model="gpt-6-luna",
            prompt_tokens=total_tokens // 2,
            completion_tokens=total_tokens - total_tokens // 2,
            total_tokens=total_tokens,
            cost=Decimal(cost),
        )
        # created_at is set on create: move it to the time of the test's request.
        ProxyRequestRecord.objects.filter(pk=record.pk).update(created_at=when.replace(tzinfo=dt_timezone.utc))

    def report(self, user_profile: UserProfile, **query):
        """The test Proxy's report of December 2026, by day unless the query says otherwise."""
        fields = {"start": date(2026, 12, 1), "end": date(2026, 12, 31), **query}
        return build_report(self.test_proxy, user_profile, ProxyUsageQuery(**fields))

    def test_scopes(self):
        self.assertEqual(usage_scope(self.user_profile), "all")
        self.assertEqual(usage_scope(self.staff_user_profile), "account")
        self.assertEqual(usage_scope(self.non_admin_user_profile), "own")

    def test_a_superuser_sees_every_account(self):
        report = self.report(self.user_profile)
        self.assertEqual(report.scope, "all")
        self.assertEqual(report.totals.requests, 5)
        self.assertEqual(report.totals.total_tokens, 6500)
        usernames = {user.username for user in report.users}
        self.assertIn(self.other_user_profile.user.username, usernames)

    def test_an_account_administrator_sees_their_account(self):
        report = self.report(self.staff_user_profile)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.totals.requests, 4)
        self.assertEqual(report.totals.total_tokens, 1500)
        self.assertAlmostEqual(report.totals.cost, 0.15)
        self.assertEqual(report.totals.errors, 1)
        usernames = {user.username for user in report.users}
        self.assertNotIn(self.other_user_profile.user.username, usernames)
        self.assertEqual(len(usernames), 3)

    def test_a_user_sees_only_their_own(self):
        report = self.report(self.non_admin_user_profile)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual([user.username for user in report.users], [self.non_admin_user_profile.user.username])

    def test_daily_periods(self):
        """One row per day of the range, with zeros for the days without requests, and requests to 23:59 UTC."""
        report = self.report(self.staff_user_profile)
        self.assertEqual(len(report.periods), 31)
        first = report.periods[0]
        self.assertEqual((first.start, first.end), (date(2026, 12, 1), date(2026, 12, 1)))
        self.assertEqual(first.requests, 2)
        self.assertEqual(first.total_tokens, 1200)
        self.assertEqual(report.periods[1].requests, 0)
        self.assertEqual(report.periods[2].errors, 1)

    def test_weekly_and_monthly_periods(self):
        weekly = self.report(self.staff_user_profile, granularity="week")
        self.assertEqual(weekly.periods[0].start, date(2026, 11, 30))
        self.assertEqual(weekly.periods[0].end, date(2026, 12, 6))
        self.assertEqual(weekly.periods[0].requests, 3)
        self.assertEqual(weekly.periods[1].requests, 1)
        monthly = self.report(self.staff_user_profile, granularity="month", start=date(2026, 11, 1))
        self.assertEqual([period.requests for period in monthly.periods], [1, 4])
        self.assertEqual(monthly.periods[0].end, date(2026, 11, 30))

    def test_one_user(self):
        """A user's trend and detail; the key breakdown follows the user, the user breakdown does not."""
        report = self.report(self.staff_user_profile, user=self.non_admin_user_profile.pk)
        self.assertEqual(report.user, self.non_admin_user_profile.pk)
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(len(report.users), 3)
        self.assertEqual([api_key.key_id for api_key in report.api_keys], [None])

    def test_one_api_key(self):
        """A key's trend and detail; the user breakdown follows the key."""
        report = self.report(self.staff_user_profile, api_key=str(KEY_ID))
        self.assertEqual(report.totals.requests, 1)
        self.assertEqual(report.totals.total_tokens, 1000)
        self.assertEqual([user.username for user in report.users], [self.user_profile.user.username])
        keys = {api_key.key_id: api_key for api_key in report.api_keys}
        self.assertEqual(keys[str(KEY_ID)].name, "test_reports_key")
        self.assertEqual(keys[None].requests, 3)

    def test_requests_without_a_key(self):
        report = self.report(self.staff_user_profile, api_key=NO_API_KEY)
        self.assertEqual(report.totals.requests, 3)

    def test_breakdowns_are_costliest_first(self):
        report = self.report(self.staff_user_profile)
        costs = [user.cost for user in report.users]
        self.assertEqual(costs, sorted(costs, reverse=True))
        self.assertEqual(report.users[0].username, self.user_profile.user.username)

    def test_invalid_api_key(self):
        with self.assertRaises(ProxyUsageQueryError):
            self.report(self.staff_user_profile, api_key="not-a-key")

    def test_default_range_ends_today(self):
        report = build_report(self.test_proxy, self.staff_user_profile, ProxyUsageQuery(granularity="month"))
        today = datetime.combine(report.end, time.min)
        self.assertEqual(len(report.periods), 12)
        self.assertEqual(report.periods[-1].start, today.date().replace(day=1))
