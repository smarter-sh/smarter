"""Test a Proxy's usage api, :mod:`smarter.apps.backoffice.proxy.api.web.reports.usage`."""

from datetime import date, datetime
from http import HTTPStatus

from django.test import Client, RequestFactory
from django.urls import reverse

from smarter.apps.backoffice.proxy.api.web.reports.urls import (
    ProxyReportsApiWebReverseNames as Names,
)
from smarter.apps.backoffice.proxy.api.web.reports.usage import query_of
from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import (
    ProxyUsageReport,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.lib.reports.periods import today_utc

from .base_classes import ProxyTestBase, create_request, delete_requests


def usage_url(proxy_id: int) -> str:
    """The url of a Proxy's usage report."""
    return reverse(f"{Names.namespace}:{Names.usage}", kwargs={"proxy_id": proxy_id})


class TestQueryOf(ProxyTestBase):
    """The query string of a report."""

    def test_query_of(self):
        request = RequestFactory().get("/", {"granularity": "week", "start": "2026-12-01", "apiKey": "none", "x": "1"})
        query = query_of(request)
        self.assertEqual(query.granularity, "week")
        self.assertEqual(query.start, date(2026, 12, 1))
        self.assertEqual(query.api_key, "none")
        self.assertIsNone(query.user)


class TestProxyUsageApi(ProxyTestBase):
    """Test the usage api, as a Proxy's Usage tab calls it."""

    test_proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_api_web_usage")
        # today, so that the default range of a monthly report has it.
        today = today_utc()
        when = datetime(today.year, today.month, today.day)
        create_request(cls.test_proxy, cls.staff_user_profile, when, 42, "0.01")

    @classmethod
    def tearDownClass(cls):
        delete_requests(cls.test_proxy)
        cls.test_proxy.delete()
        super().tearDownClass()

    def client_for(self, user) -> Client:
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_url(self):
        self.assertEqual(usage_url(7), "/api/web/proxy/reports/usage/7/")

    def test_report(self):
        response = self.client_for(self.staff_user).get(usage_url(self.test_proxy.pk), {"granularity": "month"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = ProxyUsageReport.model_validate(response.json())
        self.assertEqual(report.proxy_name, self.test_proxy.name)
        self.assertEqual(report.granularity, "month")
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.totals.requests, 1)
        self.assertEqual(report.totals.total_tokens, 42)
        self.assertIn("apiKeys", response.json())
        self.assertNotIn("paths", response.json())

    def test_invalid_queries(self):
        client = self.client_for(self.staff_user)
        url = usage_url(self.test_proxy.pk)
        for query in ({"granularity": "hour"}, {"start": "yesterday"}, {"start": "2026-12-02", "end": "2026-12-01"}):
            with self.subTest(query=query):
                response = client.get(url, query)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                self.assertTrue(response.json()["error"])

    def test_unknown_proxy(self):
        response = self.client_for(self.staff_user).get(usage_url(999999999))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_another_accounts_proxy(self):
        """A user who can't read the Proxy gets 404, as for one that doesn't exist."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(factory_account_teardown, user=user, account=account, user_profile=user_profile)
        response = self.client_for(user).get(usage_url(self.test_proxy.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_superuser_reads_any_proxy(self):
        response = self.client_for(self.admin_user).get(usage_url(self.test_proxy.pk))
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response.json()["scope"], "all")

    def test_anonymous(self):
        response = Client().get(usage_url(self.test_proxy.pk))
        self.assertIn(response.status_code, (HTTPStatus.FOUND, HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN))
