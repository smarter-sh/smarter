"""Test the previews of the welcome and Slack invitation emails, in each language."""

from django.test import RequestFactory
from django.utils import translation

from smarter.apps.core.account.models import unsubscribe_url
from smarter.apps.core.account.views.email import (
    PREVIEW_EMAIL_ADDRESS,
    EmailSlackInvitationView,
    EmailWelcomeView,
)

from .mixins import TestAccountMixin


class TestEmailWelcomeView(TestAccountMixin):
    """
    Test the language of the welcome email's preview.

    It is that of the request, or of the ``language`` parameter if there is one. The preview is a development aid and
    sends no email. :meth:`get` calls the view as the admin user.
    """

    def get(self, query: str = "", language: str = "en"):
        request = RequestFactory().get(f"/dashboard/account/email/welcome/jane/{query}")
        request.user = self.admin_user
        with translation.override(language):
            return EmailWelcomeView.as_view()(request, first_name="jane")

    def test_request_language(self):
        response = self.get(language="fr")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Bonjour Jane,", response.content.decode())

    def test_language_parameter(self):
        response = self.get("?language=pt-br", language="es")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Olá, Jane,", response.content.decode())

    def test_english(self):
        response = self.get()
        self.assertIn("Howdy Jane,", response.content.decode())

    def test_unknown_language(self):
        self.assertEqual(self.get("?language=xx").status_code, 400)


class TestEmailSlackInvitationView(TestAccountMixin):
    """
    Test the language of the Slack invitation email's preview.

    The ``language`` parameter chooses it, and an unknown language is a 400. The preview is a development aid and sends
    no email. :meth:`get` calls the view as the admin user.
    """

    def get(self, query: str = "", language: str = "en"):
        request = RequestFactory().get(f"/account/email/slack-invitation/jane/{query}")
        request.user = self.admin_user
        with translation.override(language):
            return EmailSlackInvitationView.as_view()(request, first_name="jane")

    def test_english(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("Howdy Jane,", body)
        self.assertIn("#help", body)
        self.assertIn(unsubscribe_url(PREVIEW_EMAIL_ADDRESS), body)

    def test_language_parameter(self):
        response = self.get("?language=es")
        self.assertIn("Hola, Jane:", response.content.decode())

    def test_unknown_language(self):
        self.assertEqual(self.get("?language=xx").status_code, 400)
