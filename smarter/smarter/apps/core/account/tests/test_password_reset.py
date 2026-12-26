"""Test password reset links and their email, :mod:`smarter.apps.core.account.auth.password_reset`."""

from http import HTTPStatus
from unittest import mock

from django.http import HttpResponse
from django.test import RequestFactory

from smarter.apps.core.account.auth import email_links, password_reset
from smarter.common.exceptions import SmarterValueError

from .mixins import TestAccountMixin


class TestPasswordReset(TestAccountMixin):
    """
    Test making a password reset link, emailing it, and finding its user again.

    Only a known address is sent an email. A link that isn't valid, or an email that can't be rendered, is an error.
    :meth:`setUp` patches the infrastructure email service.
    """

    def setUp(self):
        super().setUp()
        self.request = RequestFactory().get("/", HTTP_HOST="testserver")
        patcher = mock.patch.object(password_reset, "infrastructure")
        self.infrastructure = patcher.start()
        self.addCleanup(patcher.stop)

    def test_link_round_trip(self):
        """The parts of a link identify the user that it was made for."""
        link = password_reset.password_reset_link(self.request, self.non_admin_user)
        self.assertIn("/password-reset-link/", link)
        _, uidb64, token, _ = link.rsplit("/", 3)
        self.assertEqual(password_reset.user_from_reset_link(uidb64, token).pk, self.non_admin_user.pk)

    def test_link_needs_a_user(self):
        with self.assertRaises(SmarterValueError):
            password_reset.password_reset_link(self.request, "not a user")  # type: ignore[arg-type]

    def test_bad_link(self):
        with self.assertRaises(email_links.EmailLinkError) as raised:
            password_reset.user_from_reset_link("bm90LWEtdXNlcg", "not-a-token")
        self.assertIn(raised.exception.status, (HTTPStatus.BAD_REQUEST, HTTPStatus.NOT_FOUND))

    def test_email(self):
        """A known address is sent an email, without a blind copy to the administrator; an unknown one isn't."""
        self.assertTrue(password_reset.send_password_reset_email(self.request, self.non_admin_user.email))
        kwargs = self.infrastructure.email.send_email.call_args.kwargs
        self.assertEqual(kwargs["to"], self.non_admin_user.email)
        self.assertFalse(kwargs["bcc_admin"])
        self.assertFalse(password_reset.send_password_reset_email(self.request, "nobody@example.com"))
        self.infrastructure.email.send_email.assert_called_once()

    def test_email_that_cannot_render(self):
        """A template that fails to render raises, and sends nothing."""
        failed = HttpResponse(status=HTTPStatus.INTERNAL_SERVER_ERROR)
        with mock.patch.object(email_links.SmarterView, "render_clean_html", return_value=failed):
            with self.assertRaises(RuntimeError):
                password_reset.send_password_reset_email(self.request, self.non_admin_user.email)
        self.infrastructure.email.send_email.assert_not_called()
