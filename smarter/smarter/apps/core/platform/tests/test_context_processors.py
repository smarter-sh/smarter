# pylint: disable=wrong-import-position
"""Test the ``branding`` template context processor."""

from cache_results import lazy_cache
from django.test import RequestFactory

# our stuff
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.platform.context_processors import branding
from smarter.common.conf import smarter_settings


class TestContext(TestAccountMixin):
    """
    Test that the ``branding`` context has the platform's name, root url and support contacts.

    Templates and emails use these values. The processor is called directly, with a request of the account's non-admin
    user.
    """

    def test_context(self):
        """The context has every branding value, and the support email is an address."""
        rf = RequestFactory()
        request = rf.get("/")
        request.user = self.non_admin_user
        test_context = branding(request=request)

        self.assertIn("branding", test_context)
        branding_context = test_context["branding"]
        self.assertIn("root_url", branding_context)
        self.assertIn("support_phone_number", branding_context)
        self.assertIn("corporate_name", branding_context)
        self.assertIn("support_email", branding_context)
        # asset that support_email is a valid email
        self.assertIn("@", branding_context["support_email"])

    def test_root_url_is_not_the_host_of_a_request(self):
        """An email links to the platform, even if a request to another host was the first to fill the cache."""
        expected = smarter_settings.environment_url.rstrip("/")
        lazy_cache.clear()
        for host in ("support.example.com", "localhost:9357"):
            request = RequestFactory().get("/some/page/", HTTP_HOST=host)
            self.assertEqual(branding(request=request)["branding"]["root_url"], expected)
