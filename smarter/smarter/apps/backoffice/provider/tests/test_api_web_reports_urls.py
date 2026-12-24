"""Test :mod:`smarter.apps.backoffice.provider.api.web.reports.urls`: where a Provider's reports are in the web console's api."""

from django.urls import resolve, reverse

from smarter.apps.backoffice.provider.api.web.reports.urls import (
    ProviderReportsApiWebReverseNames as Names,
)
from smarter.apps.backoffice.provider.api.web.reports.usage import ProviderUsageView
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestProviderReportsUrls(SmarterTestBase):
    """The reports' url names and paths."""

    def test_reverse_names(self):
        self.assertEqual(Names.namespace, "api:web:provider:reports")
        self.assertEqual(Names.usage, "provider_usage_view")

    def test_usage_url(self):
        url = reverse(f"{Names.namespace}:{Names.usage}", kwargs={"provider_id": 7})
        self.assertEqual(url, "/api/web/provider/reports/usage/7/")

    def test_usage_url_resolves_to_its_view(self):
        match = resolve("/api/web/provider/reports/usage/7/")
        self.assertIs(match.func.view_class, ProviderUsageView)  # type: ignore[attr-defined]
        self.assertEqual(match.kwargs, {"provider_id": 7})
