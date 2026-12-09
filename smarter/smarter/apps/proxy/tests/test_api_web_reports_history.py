"""Test a Proxy's history api, :mod:`smarter.apps.proxy.api.web.reports.history`."""

from decimal import Decimal
from http import HTTPStatus

from django.test import Client, RequestFactory
from django.urls import reverse

from smarter.apps.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.proxy.api.web.reports.history import history_query_of
from smarter.apps.proxy.api.web.reports.usage_contract import (
    MAX_HISTORY_PAGE_SIZE,
    ProxyHistoryPage,
)
from smarter.apps.proxy.api.web.urls import ProxyApiWebReverseNames as Names
from smarter.apps.proxy.models import Proxy, ProxyRequestRecord

from .base_classes import ProxyTestBase


def history_url(proxy_id: int) -> str:
    """The url of a Proxy's history."""
    return reverse(f"{Names.namespace}:{Names.history}", kwargs={"proxy_id": proxy_id})


class TestHistoryQueryOf(ProxyTestBase):
    """The query string of a page."""

    def test_history_query_of(self):
        request = RequestFactory().get("/", {"limit": "20", "errorsOnly": "true", "apiKey": "none", "x": "1"})
        query = history_query_of(request)
        self.assertEqual(query.limit, 20)
        self.assertTrue(query.errors_only)
        self.assertEqual(query.api_key, "none")
        self.assertIsNone(query.before)


class TestProxyHistoryApi(ProxyTestBase):
    """Test the history api, as a Proxy's History tab calls it."""

    test_proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_api_web_history")
        for tokens in (10, 20, 30):
            ProxyRequestRecord.objects.create(
                proxy=cls.test_proxy,
                account_id=cls.account.pk,
                user_profile=cls.staff_user_profile,
                username=cls.staff_user.username,
                method="POST",
                path="chat/completions",
                status=200,
                total_tokens=tokens,
                cost=Decimal("0.01"),
            )

    @classmethod
    def tearDownClass(cls):
        ProxyRequestRecord.objects.filter(proxy=cls.test_proxy).delete()
        cls.test_proxy.delete()
        super().tearDownClass()

    def client_for(self, user) -> Client:
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_url(self):
        self.assertEqual(history_url(7), "/api/web/proxy/history/7/")

    def test_pages(self):
        client = self.client_for(self.staff_user)
        response = client.get(history_url(self.test_proxy.pk), {"limit": "2"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        first = ProxyHistoryPage.model_validate(response.json())
        self.assertEqual(first.proxy_name, self.test_proxy.name)
        self.assertEqual(len(first.entries), 2)
        self.assertIsNotNone(first.next_cursor)
        self.assertIn("nextCursor", response.json())
        response = client.get(history_url(self.test_proxy.pk), {"limit": "2", "before": str(first.next_cursor)})
        second = ProxyHistoryPage.model_validate(response.json())
        self.assertEqual(len(second.entries), 1)
        self.assertIsNone(second.next_cursor)
        ids = [entry.id for entry in first.entries + second.entries]
        self.assertEqual(len(set(ids)), 3)

    def test_invalid_queries(self):
        client = self.client_for(self.staff_user)
        url = history_url(self.test_proxy.pk)
        for query in ({"limit": str(MAX_HISTORY_PAGE_SIZE + 1)}, {"before": "not-a-cursor"}, {"apiKey": "not-a-key"}):
            with self.subTest(query=query):
                response = client.get(url, query)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                self.assertTrue(response.json()["error"])

    def test_unreadable_proxy(self):
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(factory_account_teardown, user=user, account=account, user_profile=user_profile)
        self.assertEqual(self.client_for(user).get(history_url(self.test_proxy.pk)).status_code, HTTPStatus.NOT_FOUND)
        response = self.client_for(self.staff_user).get(history_url(999999999))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
