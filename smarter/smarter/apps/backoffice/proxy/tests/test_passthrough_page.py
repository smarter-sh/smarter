"""Test the Prompt Passthrough page, :mod:`smarter.apps.backoffice.proxy.views.passthrough`, and its sidebar link."""

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.dashboard.context_processors import sidebar_context
from smarter.apps.backoffice.proxy.urls import ProxyReverseNames as Names
from smarter.apps.core.platform.sam.tests.flags import disabled_sam_apps
from smarter.lib.unittest.resource_views import assert_console_page

from .base_classes import ProxyTestBase

PAGE_URL = "/proxy/passthrough/"


class TestProxyPassthroughPage(ProxyTestBase):
    """Test the page, which the single-page console renders, and the link to it."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.staff_user)
        self.addCleanup(self.client.logout)
        sidebar_context.invalidate()  # type: ignore[attr-defined]
        self.addCleanup(sidebar_context.invalidate)  # type: ignore[attr-defined]

    def test_url(self):
        self.assertEqual(reverse(f"{Names.namespace}:{Names.passthrough}"), PAGE_URL)

    def test_is_the_consoles_page(self):
        assert_console_page(self, PAGE_URL)

    def test_sidebar_link(self):
        """Test that the sidebar links to the page while the Proxy app is enabled, and only then."""
        self.assertEqual(sidebar_context()["sidebar"]["prompt_passthrough"], PAGE_URL)
        sidebar_context.invalidate()  # type: ignore[attr-defined]
        with disabled_sam_apps("app_proxy_enable", modules=("smarter.apps.backoffice.dashboard.context_processors",)):
            sidebar = sidebar_context()["sidebar"]
        self.assertNotIn("prompt_passthrough", sidebar)
