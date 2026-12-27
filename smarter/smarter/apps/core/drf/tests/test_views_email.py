"""Test the preview of the email that sends a student their API key, :mod:`smarter.apps.core.drf.views.email`."""

from django.http import HttpResponse
from django.test import RequestFactory

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.views.email import EmailApiKeyView


class TestEmailApiKeyView(TestAccountMixin):
    """
    Test that the preview of a student's API key email renders with a fictitious key.

    A student of a course receives their API key by email. A developer who changes the email's template opens the
    preview in a browser, instead of sending an email or creating a real key. The test calls the view directly, as the
    account's admin, and checks the greeting and the example command.
    """

    def test_made_up_key(self):
        request = RequestFactory().get("/authtoken/email/api-key/jane/")
        request.user = self.admin_user
        response = EmailApiKeyView.as_view()(request, first_name="jane")
        assert isinstance(response, HttpResponse)
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("Hi Jane,", body)
        self.assertIn("--account_number 1234-5678-9012 --api_key 0123456789abcdef", body)
