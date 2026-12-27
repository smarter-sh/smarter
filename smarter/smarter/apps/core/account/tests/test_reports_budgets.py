"""Test the budget history report, :mod:`smarter.apps.core.account.reports.budgets`."""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal

from django.utils import timezone

from smarter.apps.core.account.api.web.reports.contract import (
    BUDGET_HISTORY_PERIODS,
    BudgetHistoryReport,
    BudgetHistoryRow,
)
from smarter.apps.core.account.models import (
    AggregatedCharges,
    Budget,
    ChargeTypes,
    ResourceConstraint,
    UserProfile,
)
from smarter.apps.core.account.models.budget import ResourceLock
from smarter.apps.core.account.models.charge import get_hourly_actuals
from smarter.apps.core.account.reports.budgets import (
    build_budget_history,
    first_period,
    is_over,
    limit_or_none,
    percent_of,
)

from .account_reports_fixtures import (
    AccountReportsTestBase,
)

NOW = datetime(2026, 11, 20, 10, 30, tzinfo=dt_timezone.utc)
"""The time of the reports."""

ATTACHED = datetime(2026, 1, 1, tzinfo=dt_timezone.utc)
"""When the budgets were attached."""


class TestBudgetHistory(AccountReportsTestBase):
    """
    Test the history of budgets: the spending of each past period, and who sees which budget.

    A period's spending adds the open and the aggregated charges since the budget was attached. An hourly budget's
    history covers the current month only, because older charges are kept by day. The budgets that were exceeded most
    come first. The class attaches four budgets, of different periods and units, to the users of
    :class:`~smarter.apps.core.account.tests.account_reports_fixtures.AccountReportsTestBase`, whose calls were in the
    autumn of 2026.
    """

    budgets: list[Budget]
    monthly: Budget
    daily_tokens: Budget
    hourly: Budget
    total: Budget

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.budgets = []
        cls.monthly = cls.attach("monthly", cls.non_admin_user_profile, periodic_limit=Decimal("0.45"))
        cls.daily_tokens = cls.attach(
            "daily_tokens", cls.staff_user_profile, period="day", unit="tokens", periodic_limit=Decimal("1000")
        )
        cls.hourly = cls.attach("hourly", cls.non_admin_user_profile, period="hour", periodic_limit=Decimal("0.01"))
        cls.total = cls.attach("total", cls.other_user_profile, absolute_limit=Decimal("0.80"), action="warn")

    @classmethod
    def tearDownClass(cls):
        try:
            for budget in cls.budgets:
                budget.delete()
        finally:
            super().tearDownClass()

    @classmethod
    def attach(cls, name: str, user_profile: UserProfile, start_date: datetime = ATTACHED, **fields) -> Budget:
        """Create a budget and attach it to a user, without evaluating it, which would lock the user."""
        budget = Budget.objects.create(name=f"test_budget_history_{name}_{cls.hash_suffix}", **fields)
        cls.budgets.append(budget)
        constraint = ResourceConstraint(budget=budget, resource_locator=user_profile.record_locator)
        constraint.start_date = start_date
        ResourceConstraint.objects.bulk_create([constraint])
        return budget

    def row(self, report: BudgetHistoryReport, budget: Budget) -> BudgetHistoryRow:
        """Return a budget's row of a report."""
        for row in report.budgets:
            if row.budget_id == budget.pk:
                return row
        raise AssertionError(f"{budget.name} isn't in the report")

    def ids(self, report: BudgetHistoryReport) -> set[int]:
        """Return the ids of the test's budgets that a report has."""
        ids = {budget.pk for budget in self.budgets}
        return {row.budget_id for row in report.budgets if row.budget_id in ids}

    def test_a_monthly_budget(self):
        """The history has the last twelve months, from aggregated and open charges, and marks the limit reached."""
        row = self.row(build_budget_history(self.user_profile, NOW), self.monthly)
        self.assertEqual((row.resource_kind, row.resource_name), ("UserProfile", self.non_admin_user.username))
        self.assertEqual((row.period, row.unit, row.action), ("month", "cost", "block"))
        self.assertEqual(len(row.periods), 11, "January, when it was attached, to November")
        by_month = {period.start.month: period for period in row.periods}
        self.assertAlmostEqual(by_month[9].actual, 0.90)
        self.assertAlmostEqual(by_month[10].actual, 0.50)
        self.assertAlmostEqual(by_month[11].actual, 0.45)
        self.assertEqual(by_month[9].percent, 200.0)
        self.assertEqual([month for month, period in by_month.items() if period.is_over], [9, 10, 11])
        self.assertEqual(row.periods_over, 3)
        self.assertAlmostEqual(row.periodic_actual, 0.45)
        self.assertTrue(row.is_over, "spending that equals the limit has reached it")
        self.assertIsNone(row.absolute_limit)
        self.assertIsNone(row.absolute_actual)
        self.assertFalse(row.is_locked)

    def test_a_daily_budget_of_tokens(self):
        row = self.row(build_budget_history(self.user_profile, NOW), self.daily_tokens)
        self.assertEqual(len(row.periods), BUDGET_HISTORY_PERIODS)
        self.assertEqual(row.periods[-1].start, datetime(2026, 11, 20, tzinfo=dt_timezone.utc))
        self.assertEqual(row.periods_over, 0)
        self.assertEqual(row.periodic_limit, 1000.0)

    def test_an_hourly_budget(self):
        """The history has the spending of each hour, and no hour from before this month, whose usage is kept by day."""
        report = build_budget_history(self.user_profile, datetime(2026, 11, 2, 12, 45, tzinfo=dt_timezone.utc))
        row = self.row(report, self.hourly)
        self.assertEqual(len(row.periods), BUDGET_HISTORY_PERIODS)
        self.assertAlmostEqual(row.periodic_actual, 0.15)
        self.assertEqual(row.periods_over, 1)
        early = build_budget_history(self.user_profile, datetime(2026, 11, 1, 3, 0, tzinfo=dt_timezone.utc))
        self.assertEqual(len(self.row(early, self.hourly).periods), 4)

    def test_an_absolute_limit(self):
        row = self.row(build_budget_history(self.user_profile, NOW), self.total)
        self.assertIsNone(row.periodic_limit)
        self.assertEqual((row.absolute_limit, row.absolute_actual, row.absolute_percent), (0.8, 1.0, 125.0))
        self.assertTrue(row.is_over)
        self.assertEqual(row.periods_over, 0)
        self.assertIsNone(row.periods[-1].percent)

    def test_the_start_date(self):
        """Spending from before the budget was attached isn't counted."""
        start_date = datetime(2026, 11, 3, 9, tzinfo=dt_timezone.utc)
        budget = self.attach(
            "late", self.non_admin_user_profile, start_date=start_date, periodic_limit=Decimal("10"), duration=1
        )
        row = self.row(build_budget_history(self.user_profile, NOW), budget)
        self.assertEqual(len(row.periods), 1)
        self.assertAlmostEqual(row.periodic_actual, 0.30)
        self.assertEqual(row.expires_at, datetime(2026, 12, 1, tzinfo=dt_timezone.utc))
        self.assertFalse(row.is_expired)

    def test_a_budget_that_starts_later(self):
        budget = self.attach("future", self.staff_user_profile, start_date=NOW + timedelta(days=90))
        constraint = ResourceConstraint.objects.get(budget=budget)
        self.assertEqual(first_period(constraint, NOW), datetime(2026, 11, 1, tzinfo=dt_timezone.utc))
        self.assertEqual(self.row(build_budget_history(self.user_profile, NOW), budget).periodic_actual, 0.0)

    def test_a_locked_resource(self):
        constraint = ResourceConstraint.objects.get(budget=self.monthly)
        lock = ResourceLock(
            resource_constraint=constraint,
            resource_locator=constraint.resource_locator,
            expiration_date=timezone.now() + timedelta(days=1),
        )
        ResourceLock.objects.bulk_create([lock])
        self.addCleanup(ResourceLock.objects.filter(resource_constraint=constraint).delete)
        report = build_budget_history(self.user_profile, NOW)
        self.assertTrue(self.row(report, self.monthly).is_locked)
        self.assertGreaterEqual(report.totals.locked, 1)

    def test_a_deleted_resource(self):
        budget = Budget.objects.create(name=f"test_budget_history_gone_{self.hash_suffix}")
        self.budgets.append(budget)
        constraint = ResourceConstraint(budget=budget, resource_locator="llmclient-!")
        ResourceConstraint.objects.bulk_create([constraint])
        row = self.row(build_budget_history(self.user_profile, NOW), budget)
        self.assertEqual((row.resource_kind, row.resource_name), ("LLMClient", ""))

    def test_an_api_keys_budget(self):
        budget = self.attach("api_key", self.staff_user_profile)
        ResourceConstraint.objects.filter(budget=budget).update(resource_locator=self.api_key.record_locator)
        row = self.row(build_budget_history(self.staff_user_profile, NOW), budget)
        self.assertEqual((row.resource_kind, row.resource_name), ("SmarterAuthToken", self.api_key.name))

    def test_who_sees_which_budgets(self):
        """A superuser, an account administrator, an ordinary user and an outsider each see their own scope."""
        everyone = build_budget_history(self.user_profile, NOW)
        self.assertEqual(everyone.scope, "all")
        self.assertTrue({budget.pk for budget in (self.monthly, self.hourly, self.total)} <= self.ids(everyone))
        account = build_budget_history(self.staff_user_profile, NOW)
        self.assertEqual(account.scope, "account")
        self.assertIn(self.monthly.pk, self.ids(account))
        self.assertIn(self.daily_tokens.pk, self.ids(account))
        self.assertNotIn(self.total.pk, self.ids(account))
        own = build_budget_history(self.non_admin_user_profile, NOW)
        self.assertEqual(own.scope, "own")
        self.assertIn(self.monthly.pk, self.ids(own))
        self.assertNotIn(self.daily_tokens.pk, self.ids(own))
        other = build_budget_history(self.other_user_profile, NOW)
        self.assertEqual(self.ids(other), {self.total.pk})
        self.assertEqual((other.totals.attached, other.totals.over_now), (1, 1))

    def test_the_most_overrun_are_first(self):
        rows = build_budget_history(self.user_profile, NOW).budgets
        order = [(not row.is_over, -row.periods_over) for row in rows]
        self.assertEqual(order, sorted(order))

    def test_helpers(self):
        self.assertIsNone(limit_or_none(Decimal("0")))
        self.assertIsNone(percent_of(Decimal("5"), Decimal("0")))
        self.assertFalse(is_over(Decimal("5"), Decimal("0")))
        self.assertFalse(is_over(Decimal("4"), Decimal("5")))

    def test_hourly_actuals(self):
        """Open and aggregated charges are in their hours, and only from the start."""
        locator = self.non_admin_user_profile.record_locator
        AggregatedCharges.objects.create(
            resource_locator=locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            year=2026,
            month=11,
            day=3,
            hour=12,
            records=2,
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            total_cost=Decimal("0"),
        )
        self.addCleanup(AggregatedCharges.objects.filter(resource_locator=locator, month=11, day=3).delete)
        actuals = get_hourly_actuals([locator, "llmclient-!"], datetime(2026, 11, 3, tzinfo=dt_timezone.utc))
        self.assertEqual(actuals["llmclient-!"], {})
        noon = datetime(2026, 11, 3, 12, tzinfo=dt_timezone.utc)
        self.assertEqual(list(actuals[locator]), [noon])
        self.assertEqual((actuals[locator][noon].records, actuals[locator][noon].total_tokens), (3, 302))
        self.assertEqual(get_hourly_actuals([], noon), {})
