# pylint: disable=wrong-import-position
"""Test the budget versus actual API end points, :mod:`smarter.apps.backoffice.dashboard.views.views.api.budgets`."""

from decimal import Decimal

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.dashboard.views.views.api.budgets import (
    MAX_CHARTED_BUDGETS,
    charted_constraints,
    charted_status,
    share_of_limit,
)
from smarter.apps.backoffice.dashboard.views.views.api.urls import (
    DashboardApiReverseNames,
)
from smarter.apps.core.account.models import Budget, Charge, ChargeTypes
from smarter.apps.core.account.models.budget import get_resource_lock_message
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin


class TestBudgetsApi(TestAccountMixin):
    """Test BudgetsView and BudgetSeriesView."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.non_admin_user)
        self.locator = self.non_admin_user_profile.record_locator
        self.budget = Budget.objects.create(name=f"test_budgets_api_{self.hash_suffix}", periodic_limit=Decimal("4.00"))
        self.budget.attach(self.non_admin_user_profile)
        self.charge = Charge.objects.create(
            resource_locator=self.locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=10,
            completion_tokens=10,
            total_tokens=20,
            total_cost=Decimal("1.00"),
        )

    def tearDown(self):
        self.client.logout()
        self.budget.delete()
        self.charge.delete()
        get_resource_lock_message.invalidate(self.locator)
        super().tearDown()

    def url(self, name: str, **kwargs) -> str:
        return reverse(f"{DashboardApiReverseNames.namespace}:{name}", kwargs=kwargs or None)

    def test_budgets(self):
        """Test that a user sees the status of their own budget."""
        response = self.client.post(self.url(DashboardApiReverseNames.budgets))
        self.assertEqual(response.status_code, 200)
        (status,) = (row for row in response.json() if row["budget"] == self.budget.name)
        self.assertEqual(status["periodic_actual"], 1.0)
        self.assertEqual(status["periodic_percent"], 25.0)
        self.assertFalse(status["is_locked"])

    def test_series(self):
        """Test the budget versus actual series of the user's own resource, and that others' are not found."""
        response = self.client.post(
            self.url(DashboardApiReverseNames.budget_series, resource_locator=self.locator) + "?periods=3"
        )
        self.assertEqual(response.status_code, 200)
        (data,) = response.json()
        self.assertEqual(data["series"][-1]["actual"], 1.0)
        self.assertEqual(data["series"][-1]["budget"], 4.0)

        response = self.client.post(
            self.url(DashboardApiReverseNames.budget_series, resource_locator=self.account.record_locator)
        )
        self.assertEqual(response.status_code, 404)


class TestBudgetChartApi(TestAccountMixin):
    """Test BudgetChartView: the budgets that the Budget vs Actual chart offers, by the user's role."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.addCleanup(self.client.logout)
        self.suffix = self.hash_suffix
        # the user's own budget, which they spent against recently.
        self.user_budget = self.budget("user", self.non_admin_user_profile)
        self.charge(self.non_admin_user_profile.record_locator)
        # the account's budget, which no one spent against.
        self.account_budget = self.budget("account", self.account)
        # the admin's own budget, which they never spent against.
        self.idle_budget = self.budget("idle", self.user_profile)

    def budget(self, name: str, resource) -> Budget:
        budget = Budget.objects.create(name=f"test_budget_chart_{name}_{self.suffix}", periodic_limit=Decimal("4.00"))
        self.addCleanup(budget.delete)
        budget.attach(resource)
        return budget

    def charge(self, locator: str, cost: str = "1.00") -> Charge:
        charge = Charge.objects.create(
            resource_locator=locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=10,
            completion_tokens=10,
            total_tokens=20,
            total_cost=Decimal(cost),
        )
        self.addCleanup(charge.delete)
        self.addCleanup(get_resource_lock_message.invalidate, locator)
        return charge

    def be_staff(self, user) -> None:
        """Make the user staff, for this test only."""
        user.is_staff = True
        user.save(update_fields=["is_staff"])

        def restore():
            user.is_staff = False
            user.save(update_fields=["is_staff"])

        self.addCleanup(restore)

    def charted(self, user) -> dict:
        self.client.force_login(user)
        response = self.client.post(
            reverse(f"{DashboardApiReverseNames.namespace}:{DashboardApiReverseNames.budget_chart}")
        )
        self.assertEqual(response.status_code, 200)
        ours = (self.user_budget.name, self.account_budget.name, self.idle_budget.name)
        return {row["budget"]: row for row in response.json() if row["budget"] in ours}

    def test_user_sees_their_own_budget(self):
        charted = self.charted(self.non_admin_user)
        self.assertEqual(set(charted), {self.user_budget.name})
        status = charted[self.user_budget.name]
        self.assertEqual(status["periodic_actual"], 1.0)
        self.assertEqual(status["resource_kind"], "UserProfile")
        self.assertEqual(status["resource_name"], self.non_admin_user_profile.name)

    def test_user_without_a_budget_sees_none(self):
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(factory_account_teardown, user, account, user_profile)
        self.client.force_login(user)
        response = self.client.post(
            reverse(f"{DashboardApiReverseNames.namespace}:{DashboardApiReverseNames.budget_chart}")
        )
        self.assertEqual(response.json(), [])

    def test_staff_sees_their_account_and_its_active_users(self):
        self.be_staff(self.non_admin_user)
        charted = self.charted(self.non_admin_user)
        # the account's budget although it is idle, the user's who spent, not the idle admin's.
        self.assertEqual(set(charted), {self.user_budget.name, self.account_budget.name})

    def test_superuser_sees_the_recently_active(self):
        charted = self.charted(self.admin_user)
        self.assertEqual(set(charted), {self.user_budget.name})
        self.charge(self.account.record_locator)
        self.assertEqual(set(self.charted(self.admin_user)), {self.user_budget.name, self.account_budget.name})

    def test_spending_at_no_cost_is_not_interesting(self):
        """Tokens used at no cost, e.g. on a free model, spend nothing against a budget in dollars."""
        self.charge(self.account.record_locator, cost="0")
        self.assertEqual(set(self.charted(self.admin_user)), {self.user_budget.name})

    def test_most_used_first_and_at_most_ten(self):
        constraints = []
        for index in range(MAX_CHARTED_BUDGETS + 2):
            budget = self.budget(f"ranked{index}", f"llmclient-ranked{index}{self.suffix}")
            # budget n has spent n + 1 dollars of its 4 dollar limit.
            self.charge(f"llmclient-ranked{index}{self.suffix}", cost=str(index + 1))
            constraints.append(budget.constraints.get())  # type: ignore[attr-defined]
        charted = charted_constraints(self.user_profile)
        self.assertEqual(len(charted), MAX_CHARTED_BUDGETS)
        self.assertEqual(charted[0], constraints[-1])
        self.assertNotIn(constraints[0], charted)

    def test_a_plugin_budget_is_never_charted(self):
        locator = f"pluginmeta-busy{self.suffix}"
        budget = self.budget("plugin", locator)
        self.charge(locator, cost="3.00")
        charted = charted_constraints(self.user_profile)
        self.assertNotIn(budget.constraints.get(), charted)  # type: ignore[attr-defined]

    def test_staff_account_budget_comes_first(self):
        self.be_staff(self.non_admin_user)
        charted = charted_constraints(self.non_admin_user_profile)
        self.assertEqual(charted[0].budget, self.account_budget)

    def test_share_of_a_budget_without_a_periodic_limit(self):
        budget = Budget.objects.create(
            name=f"test_budget_chart_absolute_{self.suffix}", periodic_limit=Decimal("0"), absolute_limit=Decimal("8")
        )
        self.addCleanup(budget.delete)
        (constraint,) = budget.attach(self.non_admin_user_profile)
        self.assertEqual(share_of_limit(constraint, Decimal("2")), Decimal("0.25"))
        budget.absolute_limit = Decimal("0")
        self.assertEqual(share_of_limit(constraint, Decimal("2")), Decimal("2"))

    def test_resource_that_no_longer_exists(self):
        budget = self.budget("gone", self.non_admin_user_profile)
        constraint = budget.constraints.get()  # type: ignore[attr-defined]
        constraint.resource_locator = "userprofile-gone"
        constraint.save()
        status = charted_status(constraint)
        self.assertIsNone(status["resource_kind"])
        self.assertIsNone(status["resource_name"])
