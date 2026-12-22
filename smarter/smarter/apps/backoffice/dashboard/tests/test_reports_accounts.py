"""Test :mod:`smarter.apps.backoffice.dashboard.reports.accounts`: the account summary and an account's detail."""

from datetime import date, datetime
from datetime import timezone as dt_timezone
from http import HTTPStatus

from smarter.apps.backoffice.dashboard.reports.accounts import (
    ACTIVITY_SIZE,
    account_activity,
    account_resources,
    build_account_detail,
    build_account_summary,
    detail_account,
    latest,
    month_actuals,
    month_range,
)
from smarter.apps.core.account.api.web.reports.contract import (
    AccountDetailQuery,
    AccountSummaryQuery,
)
from smarter.apps.core.account.models import User
from smarter.apps.core.account.reports.users import owned_resource_models
from smarter.apps.core.account.tests.account_reports_fixtures import (
    AUTUMN,
    LAST_LOGIN,
    AccountReportsTestBase,
)
from smarter.apps.core.journal.models import SAMJournal
from smarter.lib.reports.periods import UsageQueryError
from smarter.lib.unittest.base_classes import SmarterTestBase

NOVEMBER = AccountSummaryQuery(month="2026-11")
"""The month of most of the class's calls."""


class TestHelpers(SmarterTestBase):
    """The small helpers."""

    def test_month_range(self):
        self.assertEqual(month_range("2026-02", date(2026, 12, 11)), (date(2026, 2, 1), date(2026, 2, 28)))
        self.assertEqual(month_range("2026-12", date(2026, 1, 1)), (date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual(month_range(None, date(2026, 12, 11)), (date(2026, 12, 1), date(2026, 12, 31)))

    def test_latest(self):
        earlier = datetime(2026, 1, 1, tzinfo=dt_timezone.utc)
        later = datetime(2026, 2, 1, tzinfo=dt_timezone.utc)
        self.assertEqual(latest(earlier, later), later)
        self.assertEqual(latest(later, earlier), later)
        self.assertEqual(latest(None, earlier), earlier)
        self.assertEqual(latest(earlier, None), earlier)
        self.assertIsNone(latest(None, None))


class TestAccountSummary(AccountReportsTestBase):
    """The account summary."""

    def row_of(self, report, account_id: int):
        """The report's row of an account."""
        for row in report.accounts:
            if row.account_id == account_id:
                return row
        raise AssertionError(f"account {account_id} isn't in the report")

    def test_an_administrators_summary(self):
        """Their account, with its users, its last activity, and its usage in the month."""
        report = build_account_summary(self.staff_user_profile, NOVEMBER)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.month, "2026-11")
        self.assertEqual(report.start, date(2026, 11, 1))
        self.assertEqual(report.end, date(2026, 11, 30))
        self.assertEqual([row.account_id for row in report.accounts], [self.account.pk])
        row = report.accounts[0]
        self.assertEqual(row.company_name, self.account.company_name)
        self.assertEqual(row.account_number, self.account.account_number)
        self.assertEqual(row.created_at, self.account.created_at)
        self.assertTrue(row.is_active)
        self.assertEqual(row.users, 4)
        self.assertEqual(row.requests, 2)
        self.assertEqual(row.total_tokens, 450)
        self.assertAlmostEqual(row.cost, 0.45)
        # the non-admin signed in after the account's last call.
        last_activity = row.last_activity
        assert last_activity is not None
        self.assertGreaterEqual(last_activity, LAST_LOGIN)
        self.assertEqual(report.users, 4)
        self.assertEqual(report.totals.requests, 2)

    def test_another_month(self):
        query = AccountSummaryQuery(month="2026-10", account=self.account.company_name)
        report = build_account_summary(self.user_profile, query)
        row = report.accounts[0]
        self.assertEqual(row.requests, 2)
        self.assertEqual(row.total_tokens, 22)
        self.assertAlmostEqual(row.cost, 0.52)

    def test_a_superusers_summary(self):
        """Every account, by company name; the rows add up to the totals."""
        report = build_account_summary(self.user_profile, AccountSummaryQuery(month="2026-11", account="TestAccount_"))
        self.assertEqual(report.scope, "all")
        names = [row.company_name for row in report.accounts]
        self.assertEqual(names, sorted(names))
        other = self.row_of(report, self.other_account.pk)
        self.assertEqual(other.users, 1)
        self.assertEqual(other.requests, 1)
        self.assertAlmostEqual(other.cost, 1.0)
        # the other user never signed in: the account's last activity is its last call.
        self.assertEqual(other.last_activity, datetime(2026, 11, 9, 12, tzinfo=dt_timezone.utc))
        requests = sum(row.requests for row in report.accounts)
        self.assertEqual(requests, report.totals.requests)
        users = sum(row.users for row in report.accounts)
        self.assertEqual(users, report.users)

    def test_the_account_filter(self):
        query = AccountSummaryQuery(month="2026-11", account=self.other_account.company_name.lower())
        report = build_account_summary(self.user_profile, query)
        self.assertEqual([row.account_id for row in report.accounts], [self.other_account.pk])
        self.assertEqual(report.account, self.other_account.company_name.lower())

    def test_a_member_sees_no_accounts(self):
        """An account's usage is all of its users': a member who administers none sees none."""
        report = build_account_summary(self.non_admin_user_profile, NOVEMBER)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.accounts, [])
        self.assertEqual(report.users, 0)
        self.assertEqual(report.totals.requests, 0)

    def test_this_month_by_default(self):
        report = build_account_summary(self.staff_user_profile, AccountSummaryQuery())
        self.assertEqual(report.start.day, 1)
        self.assertEqual(report.month, report.start.strftime("%Y-%m"))

    def test_month_actuals_skips_later_days(self):
        """A day after the range's end isn't counted."""
        locator = self.account.record_locator
        actuals = month_actuals([locator], date(2026, 11, 1), date(2026, 11, 2))
        self.assertEqual(actuals[locator].records, 1)


class TestAccountDetail(AccountReportsTestBase):
    """An account's detail."""

    def journal(self, user: User, command: str) -> SAMJournal:
        """Journal a command that a user ran, deleted after the test."""
        entry = SAMJournal.objects.create_entry(
            user=user,
            thing="Secret",
            command=command,
            request={},
            response={},
            status_code=HTTPStatus.OK,
        )
        self.addCleanup(entry.delete)
        return entry

    def test_who_may_see_an_account(self):
        """A superuser any account, an administrator their own, a member none."""
        self.assertEqual(detail_account(self.user_profile, self.other_account.pk), self.other_account)
        self.assertEqual(detail_account(self.staff_user_profile, self.account.pk), self.account)
        self.assertIsNone(detail_account(self.staff_user_profile, self.other_account.pk))
        self.assertIsNone(detail_account(self.non_admin_user_profile, self.account.pk))

    def test_an_accounts_detail(self):
        """Its attributes, users, last activity and usage by month."""
        report = build_account_detail(self.staff_user_profile, self.account, AccountDetailQuery.model_validate(AUTUMN))
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.account_id, self.account.pk)
        self.assertEqual(report.company_name, self.account.company_name)
        self.assertEqual(report.account_number, self.account.account_number)
        self.assertEqual(report.currency, self.account.currency or "")
        self.assertEqual(report.created_at, self.account.created_at)
        self.assertTrue(report.is_active)
        self.assertEqual(report.users, 4)
        self.assertEqual(report.last_login, LAST_LOGIN)
        last_activity = report.last_activity
        assert last_activity is not None
        self.assertGreaterEqual(last_activity, LAST_LOGIN)
        self.assertEqual(report.pending_deployments, 0)
        self.assertEqual(report.start, date(2026, 9, 1))
        self.assertEqual(report.end, date(2026, 11, 30))
        self.assertEqual(
            [month.start for month in report.months], [date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)]
        )
        # the aggregated September calls were charged to the user alone; the others to the account too.
        self.assertEqual([month.requests for month in report.months], [0, 2, 2])
        self.assertEqual(report.totals.requests, 4)
        self.assertEqual(report.totals.total_tokens, 472)
        self.assertAlmostEqual(report.totals.cost, 0.97)
        self.assertEqual(report.lifetime.requests, 4)

    def test_another_accounts_detail(self):
        report = build_account_detail(self.user_profile, self.other_account, AccountDetailQuery.model_validate(AUTUMN))
        self.assertEqual(report.scope, "all")
        self.assertEqual(report.users, 1)
        self.assertIsNone(report.last_login)
        self.assertEqual(report.last_activity, datetime(2026, 11, 9, 12, tzinfo=dt_timezone.utc))
        self.assertEqual(report.totals.requests, 1)

    def test_a_bad_range(self):
        query = AccountDetailQuery(start=date(2026, 11, 1), end=date(2026, 10, 1))
        with self.assertRaises(UsageQueryError):
            build_account_detail(self.user_profile, self.account, query)

    def test_resources(self):
        """A count for every kind that a user may own, including the account's secret and API key."""
        counts = account_resources(self.account)
        kinds = [count.kind for count in counts]
        self.assertEqual(kinds, [model_class.__name__ for model_class in owned_resource_models()])
        by_kind = {count.kind: count.count for count in counts}
        self.assertGreaterEqual(by_kind["Secret"], 1)
        self.assertGreaterEqual(by_kind["SmarterAuthToken"], 1)
        other = {count.kind: count.count for count in account_resources(self.other_account)}
        self.assertEqual(other["Secret"], 0)

    def test_activity(self):
        """The account's users' latest commands that change something or use tokens, newest first."""
        applied = self.journal(self.non_admin_user, "apply")
        self.journal(self.non_admin_user, "get")
        self.journal(self.other_user, "apply")
        deleted = self.journal(self.staff_user, "delete")
        activity = account_activity(self.account)
        keys = [(item.username, item.command) for item in activity[:2]]
        self.assertEqual(keys, [(self.staff_user.username, "delete"), (self.non_admin_user.username, "apply")])
        self.assertEqual(activity[0].created_at, deleted.created_at)
        self.assertEqual(activity[1].created_at, applied.created_at)
        self.assertEqual(activity[0].thing, "Secret")
        self.assertEqual(activity[0].status_code, HTTPStatus.OK)
        self.assertIsNone(activity[0].total_tokens)
        commands = {item.command for item in activity}
        self.assertNotIn("get", commands)
        usernames = {item.username for item in activity}
        self.assertNotIn(self.other_user.username, usernames)
        self.assertLessEqual(len(activity), ACTIVITY_SIZE)
