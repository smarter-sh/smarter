# pylint: disable=wrong-import-position
"""Test the account app's context processor, :func:`smarter.apps.core.account.context_processors.base`."""

from django.test import RequestFactory
from django.urls import get_urlconf, set_urlconf

from smarter.apps.core.account.context_processors import base

# our stuff
from .mixins import TestAccountMixin


class TestContext(TestAccountMixin):
    """
    Test the context that every Django template gets, with the account's and the sign-in pages' urls.

    The tests call the context processor with a request of the non-admin user. The urls must also resolve on the host of
    a deployed LLMClient, whose urlconf doesn't have them.
    """

    def test_context(self):
        """The context has the account and its authentication urls."""
        rf = RequestFactory()
        request = rf.get("/login/")
        request.user = self.non_admin_user
        test_context = base(request=request)

        self.assertIn("account", test_context)
        self.assertIn("account_authentication", test_context)

    def test_context_on_a_deployed_llmclient_host(self):
        """The console's urls resolve while a deployed LLMClient's urlconf is active."""
        rf = RequestFactory()
        request = rf.get("/")
        request.user = self.non_admin_user
        previous = get_urlconf()
        self.addCleanup(set_urlconf, previous)
        set_urlconf("smarter.urls.llmclients")

        test_context = base(request=request)

        self.assertEqual(test_context["account_authentication"]["forgot_password_url"], "/password-reset-request/")
