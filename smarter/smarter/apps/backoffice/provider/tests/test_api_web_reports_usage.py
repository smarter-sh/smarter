"""Test a Provider's usage api, :mod:`smarter.apps.backoffice.provider.api.web.reports.usage`, as its Reports tab calls it."""

from datetime import date
from http import HTTPStatus

from django.test import Client, RequestFactory
from django.urls import reverse

from smarter.apps.backoffice.provider.api.web.reports.urls import (
    ProviderReportsApiWebReverseNames as Names,
)
from smarter.apps.backoffice.provider.api.web.reports.usage import (
    query_of,
    readable_provider,
)
from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ProviderUsageReport,
)
from smarter.apps.backoffice.provider.tests.usage_fixtures import ProviderUsageTestBase
from smarter.apps.core.account.models import User
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)

NOVEMBER = {"start": "2026-11-01", "end": "2026-11-30"}


def usage_url(provider_id: int) -> str:
    """The url of a Provider's usage report."""
    retval = reverse(f"{Names.namespace}:{Names.usage}", kwargs={"provider_id": provider_id})
    return retval


class TestQueryOf(ProviderUsageTestBase):
    """The query string of a report."""

    def test_query_of(self):
        """The query's fields, and nothing else; an empty field is its default."""
        query_string = {"granularity": "week", "start": "2026-11-01", "apiKey": "none", "user": "", "x": "1"}
        request = RequestFactory().get("/", query_string)
        query = query_of(request)
        self.assertEqual(query.granularity, "week")
        self.assertEqual(query.start, date(2026, 11, 1))
        self.assertIsNone(query.end)
        self.assertEqual(query.api_key, "none")
        self.assertIsNone(query.user)

    def test_defaults(self):
        query = query_of(RequestFactory().get("/"))
        self.assertEqual(query.granularity, "day")
        self.assertIsNone(query.start)
        self.assertIsNone(query.api_key)

    def test_readable_provider(self):
        """A superuser reads any Provider; another account's user reads none of this account's."""
        self.assertEqual(readable_provider(self.user_profile, self.provider.pk), self.provider)
        self.assertEqual(readable_provider(self.non_admin_user_profile, self.provider.pk), self.provider)
        self.assertIsNone(readable_provider(self.other_user_profile, self.provider.pk))
        self.assertIsNone(readable_provider(self.user_profile, 999999999))


class TestProviderUsageApi(ProviderUsageTestBase):
    """Test the usage api, as a Provider's Reports tab calls it."""

    def client_for(self, user: User) -> Client:
        """A client signed in as a user, for one test."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_a_member(self):
        """A member of the Provider's account gets their own calls, without billing."""
        response = self.client_for(self.non_admin_user).get(usage_url(self.provider.pk), NOVEMBER)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertIsNone(data["billing"])
        self.assertIn("apiKeys", data)
        report = ProviderUsageReport.model_validate(data)
        self.assertEqual(report.provider_name, self.provider.name)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.totals.requests, 1)

    def test_an_account_administrator(self):
        response = self.client_for(self.staff_user).get(
            usage_url(self.provider.pk), {**NOVEMBER, "granularity": "week"}
        )
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = ProviderUsageReport.model_validate(response.json())
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.granularity, "week")
        self.assertEqual(report.totals.requests, 2)
        self.assertIsNone(report.billing)

    def test_a_superuser(self):
        """A superuser gets every call, and the billing, here unsupported, so that nothing is requested."""
        response = self.client_for(self.admin_user).get(usage_url(self.provider.pk), NOVEMBER)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertEqual(data["scope"], "all")
        self.assertEqual(data["totals"]["requests"], 7)
        self.assertEqual(data["billing"]["status"], "unsupported")
        self.assertAlmostEqual(data["billing"]["recordedCost"], 1.40)

    def test_filters(self):
        """The user and apiKey filters, from the query string."""
        client = self.client_for(self.admin_user)
        url = usage_url(self.provider.pk)
        by_user = client.get(url, {**NOVEMBER, "user": str(self.staff_user_profile.pk)}).json()
        self.assertEqual(by_user["user"], self.staff_user_profile.pk)
        self.assertEqual(by_user["totals"]["requests"], 1)
        by_key = client.get(url, {**NOVEMBER, "apiKey": str(self.api_key.key_id)}).json()
        self.assertEqual(by_key["apiKey"], str(self.api_key.key_id))
        self.assertEqual(by_key["totals"]["requests"], 1)

    def test_invalid_queries(self):
        client = self.client_for(self.staff_user)
        url = usage_url(self.provider.pk)
        queries = (
            {"granularity": "hour"},
            {"start": "yesterday"},
            {"user": "someone"},
            {"start": "2026-11-02", "end": "2026-11-01"},
            {"apiKey": "not-a-key-id"},
            {"granularity": "day", "start": "2020-01-01", "end": "2026-11-30"},
        )
        for query in queries:
            with self.subTest(query=query):
                response = client.get(url, query)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:500])
                self.assertTrue(response.json()["error"])

    def test_unknown_provider(self):
        response = self.client_for(self.staff_user).get(usage_url(999999999))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_another_accounts_provider(self):
        """A user who can't read the Provider gets 404, as for one that doesn't exist."""
        response = self.client_for(self.other_user).get(usage_url(self.provider.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_a_new_account(self):
        """A user of an account that has never used the Provider gets 404 too."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(factory_account_teardown, user=user, account=account, user_profile=user_profile)
        response = self.client_for(user).get(usage_url(self.provider.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_anonymous(self):
        response = Client().get(usage_url(self.provider.pk))
        self.assertIn(response.status_code, (HTTPStatus.FOUND, HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN))
