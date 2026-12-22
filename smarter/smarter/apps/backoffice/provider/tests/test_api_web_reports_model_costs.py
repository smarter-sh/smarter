"""Test the Model costs api, :mod:`smarter.apps.backoffice.provider.api.web.reports.model_costs`, as the Reports page calls it."""

from http import HTTPStatus

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.provider.api.web.reports.model_costs import INVALID_RANGE
from smarter.apps.backoffice.provider.api.web.reports.urls import (
    ProviderReportsApiWebReverseNames as Names,
)
from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ModelCostDetailReport,
    ModelCostsReport,
)
from smarter.apps.backoffice.provider.tests.usage_fixtures import (
    LUNA,
    ProviderUsageTestBase,
)
from smarter.apps.core.account.models import User

NOVEMBER = {"start": "2026-11-01", "end": "2026-11-30"}
REVERSED = {"start": "2026-11-30", "end": "2026-11-01"}


class TestModelCostsApi(ProviderUsageTestBase):
    """The two reports' answers."""

    costs_url = reverse(f"{Names.namespace}:{Names.model_costs}")
    detail_url = reverse(f"{Names.namespace}:{Names.model_cost_detail}")

    def client_for(self, user: User) -> Client:
        """A client signed in as a user, for one test."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_urls(self):
        self.assertEqual(self.costs_url, "/api/web/provider/reports/model-costs/")
        self.assertEqual(self.detail_url, "/api/web/provider/reports/model-costs/model/")

    def test_model_costs(self):
        response = self.client_for(self.staff_user).get(self.costs_url, NOVEMBER)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = ModelCostsReport.model_validate(response.json())
        self.assertEqual(report.totals.requests, 2)

    def test_a_models_detail(self):
        query = {**NOVEMBER, "provider": str(self.provider.pk), "model": LUNA, "granularity": "month"}
        response = self.client_for(self.staff_user).get(self.detail_url, query)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = ModelCostDetailReport.model_validate(response.json())
        self.assertEqual(report.model, LUNA)
        self.assertEqual(len(report.periods), 1)

    def test_invalid_queries(self):
        client = self.client_for(self.admin_user)
        detail = {"provider": str(self.provider.pk), "model": LUNA}
        for url, query in (
            (self.costs_url, {"granularity": "hour"}),
            (self.costs_url, REVERSED),
            (self.detail_url, NOVEMBER),
            (self.detail_url, {**detail, **REVERSED}),
        ):
            with self.subTest(url=url, query=query):
                response = client.get(url, query)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(client.get(self.costs_url, REVERSED).json()["error"], INVALID_RANGE)

    def test_a_provider_that_the_user_may_not_read(self):
        query = {"provider": str(self.provider.pk), "model": LUNA}
        response = self.client_for(self.other_user).get(self.detail_url, query)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_anonymous(self):
        for url in (self.costs_url, self.detail_url):
            self.assertNotEqual(Client().get(url).status_code, HTTPStatus.OK)
