# pylint: disable=wrong-import-position
"""Test the Budget pages of the web console: the list view, its API, the delete API and the detail view."""

from decimal import Decimal

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.api.web.urls import ApiWebReverseNames
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames as WebNames
from smarter.apps.core.account.models import Budget, Charge, ChargeTypes
from smarter.apps.core.account.models.budget import get_resource_lock_message
from smarter.apps.core.account.views.budget.urls import BudgetReverseNames
from smarter.tests.resource_views import (
    assert_console_page,
    assert_no_resource,
    resource_detail_json,
)

from .mixins import TestAccountMixin


def url(name: str, **kwargs) -> str:
    return reverse(f"{BudgetReverseNames.namespace}:{name}", kwargs=kwargs or None)


def web_url(name: str, **kwargs) -> str:
    return reverse(f"{WebNames.namespace}:{name}", kwargs=kwargs or None)


class TestBudgetConsole(TestAccountMixin):
    """
    Test which budgets the web console shows a user, and who may delete one.

    A user sees the budgets that are attached to them, with their spending, and only a superuser sees every budget or
    deletes one. :meth:`setUp` attaches one budget to the non-admin user, charges the user, and creates a second budget
    that is attached to nothing.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.budget = Budget.objects.create(
            name=f"test_budget_console_{self.hash_suffix}", periodic_limit=Decimal("1.00")
        )
        self.addCleanup(Budget.objects.filter(pk=self.budget.pk).delete)
        self.budget.attach(self.non_admin_user_profile)
        self.other = Budget.objects.create(name=f"test_budget_console_other_{self.hash_suffix}")
        self.addCleanup(Budget.objects.filter(pk=self.other.pk).delete)
        locator = self.non_admin_user_profile.record_locator
        charge = Charge.objects.create(
            resource_locator=locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            total_cost=Decimal("2.00"),
        )
        self.addCleanup(charge.delete)
        self.addCleanup(get_resource_lock_message.invalidate, locator)

    def tearDown(self):
        self.client.logout()
        super().tearDown()

    def names(self, response) -> list[str]:
        return [budget["name"] for budget in response.json()["objects"]]

    def test_list_view(self):
        """The list page at ``/budget/`` is the single-page console's."""
        self.assertEqual(url(BudgetReverseNames.listview), "/budget/")
        self.client.force_login(self.non_admin_user)
        assert_console_page(self, url(BudgetReverseNames.listview))

    def test_web_api_paths(self):
        """The list page's endpoints are in the web console's API."""
        self.assertEqual(web_url(WebNames.budget_listview), "/api/web/account/budget/listview/")
        self.assertEqual(web_url(WebNames.budget_delete, budget_id=1), "/api/web/account/budget/delete/1/")

    def test_list_api(self):
        """Test that a user sees the budgets attached to them, with their spending, and a superuser sees all."""
        self.client.force_login(self.non_admin_user)
        response = self.client.post(web_url(WebNames.budget_listview))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["isSuperuser"])
        self.assertIn(self.budget.name, self.names(response))
        self.assertNotIn(self.other.name, self.names(response))
        (budget,) = (b for b in response.json()["objects"] if b["name"] == self.budget.name)
        (status,) = budget["resourceStatus"]
        self.assertEqual(status["periodicActual"], 2.0)
        self.assertTrue(status["isLocked"])
        self.assertEqual(status["resource"]["kind"], "User")
        self.assertIn("/series/", status["seriesUrl"])
        self.assertEqual(budget["manifestUrl"], url(BudgetReverseNames.detailview, hashed_id=self.budget.hashed_id))

        self.client.force_login(self.admin_user)
        response = self.client.post(web_url(WebNames.budget_listview))
        self.assertTrue(response.json()["isSuperuser"])
        self.assertIn(self.other.name, self.names(response))

    def test_delete_api(self):
        """Test that only superusers may delete a budget."""
        self.client.force_login(self.non_admin_user)
        response = self.client.post(web_url(WebNames.budget_delete, budget_id=self.other.pk))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Budget.objects.filter(pk=self.other.pk).exists())

        self.client.force_login(self.admin_user)
        response = self.client.post(web_url(WebNames.budget_delete, budget_id=self.other.pk))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Budget.objects.filter(pk=self.other.pk).exists())

    def test_detail_view(self):
        """The detail page is the console's, and its API returns the manifests of the user's own budgets only."""
        self.client.force_login(self.non_admin_user)
        assert_no_resource(self, self.other.record_locator)
        detail = resource_detail_json(self, self.budget.record_locator)
        self.assertEqual(detail["name"], self.budget.name)
        self.assertIn(self.budget.name, detail["manifest"] or "", detail["manifestError"])
        self.assertIn("periodicLimit", detail["manifest"] or "")
        assert_console_page(self, url(BudgetReverseNames.detailview, hashed_id=self.budget.hashed_id))

    def test_sidebar_links_to_budgets(self):
        """Test that the console's sidebar, from its session, links to Budgets."""
        self.client.force_login(self.non_admin_user)
        response = self.client.get(reverse(f"{ApiWebReverseNames.namespace}:{ApiWebReverseNames.console_session_view}"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["sidebar"]["budgets"], url(BudgetReverseNames.listview))
