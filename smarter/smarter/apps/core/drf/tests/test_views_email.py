"""Test the dev preview view of the email that brings a student their API key."""

from django.http import HttpResponse
from django.test import RequestFactory

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.views.email import EmailApiKeyView


class TestEmailApiKeyView(TestAccountMixin):
    """Test the preview of the email that brings a student their API key."""

    def test_made_up_key(self):
        request = RequestFactory().get("/authtoken/email/api-key/jane/")
        request.user = self.admin_user
        response = EmailApiKeyView.as_view()(request, first_name="jane")
        assert isinstance(response, HttpResponse)
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("Hi Jane,", body)
        self.assertIn("--account_number 1234-5678-9012 --api_key 0123456789abcdef", body)
