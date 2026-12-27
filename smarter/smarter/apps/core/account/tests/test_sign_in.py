"""Test signing in with an email address, and signing up, :mod:`smarter.apps.core.account.auth.sign_in`."""

from unittest import mock

from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpResponse
from django.test import RequestFactory

from smarter.apps.core.account.auth import sign_in
from smarter.apps.core.account.auth.login_audit import LoginFailure
from smarter.apps.core.account.models import User

from .mixins import TestAccountMixin

PASSWORD = "Correct-Horse-Battery-9"


class TestSignIn(TestAccountMixin):
    """
    Test signing in with an email address, and signing up with a new one.

    An email address is unique in any case. A failed sign-in is audited with its reason. A new user is inactive until
    they follow the emailed link, and only the correct password reveals that an account is waiting for that.
    :meth:`setUp` creates a user with a known password, and :meth:`request` returns a request with a session. The audit
    and the activation email are patched.
    """

    def setUp(self):
        super().setUp()
        self.email = f"sign_in_{self.hash_suffix}@example.com"
        self.user = User.objects.create_user(self.email, email=self.email, password=PASSWORD)
        self.addCleanup(User.objects.filter(email__iexact=self.email).delete)

    def request(self):
        request = RequestFactory().post("/api/web/account/login/")
        SessionMiddleware(lambda r: HttpResponse()).process_request(request)
        return request

    def test_sign_in(self):
        request = self.request()
        user = sign_in.sign_in_with_email(request, self.email, PASSWORD)
        self.assertEqual(user.pk, self.user.pk)  # type: ignore[union-attr]

    def test_failures_are_audited(self):
        """An unknown address and a wrong password both fail, and each is audited with its reason."""
        with mock.patch.object(sign_in, "log_login_failure") as log_login_failure:
            self.assertIsNone(sign_in.sign_in_with_email(self.request(), "nobody@example.com", PASSWORD))
            log_login_failure.assert_called_once_with("nobody@example.com", LoginFailure.UNKNOWN_ACCOUNT)
            log_login_failure.reset_mock()
            self.assertIsNone(sign_in.sign_in_with_email(self.request(), self.email, "wrong"))
            log_login_failure.assert_called_once()

    def test_inactive_subscription(self):
        """Only the correct password of an active user reveals an inactive subscription, and only it is audited so."""
        with (
            mock.patch.object(sign_in, "switch_is_active", return_value=True),
            mock.patch.object(sign_in, "verify_payment_status", return_value=False) as verify_payment_status,
        ):
            self.assertFalse(sign_in.has_inactive_subscription("nobody@example.com", PASSWORD))
            self.assertFalse(sign_in.has_inactive_subscription(self.email, "wrong"))
            verify_payment_status.assert_not_called()
            self.assertTrue(sign_in.has_inactive_subscription(self.email, PASSWORD))
            verify_payment_status.assert_called_once_with(self.email, self.email)
            with (
                mock.patch.object(sign_in, "authenticate", return_value=None),
                mock.patch.object(sign_in, "log_login_failure") as log_login_failure,
            ):
                self.assertIsNone(sign_in.sign_in_with_email(self.request(), self.email, PASSWORD))
            log_login_failure.assert_called_once_with(self.email, LoginFailure.INACTIVE_SUBSCRIPTION)
            User.objects.filter(pk=self.user.pk).update(is_active=False)
            self.assertFalse(sign_in.has_inactive_subscription(self.email, PASSWORD))

    def test_inactive_subscription_without_multitenant_authentication(self):
        """While multitenant authentication is off, no subscription is checked."""
        with (
            mock.patch.object(sign_in, "switch_is_active", return_value=False),
            mock.patch.object(sign_in, "verify_payment_status") as verify_payment_status,
        ):
            self.assertFalse(sign_in.has_inactive_subscription(self.email, PASSWORD))
        verify_payment_status.assert_not_called()

    def test_email_is_taken_in_any_case(self):
        self.assertTrue(sign_in.email_is_taken(self.email.upper()))
        self.assertFalse(sign_in.email_is_taken("nobody@example.com"))

    def test_sign_up_creates_an_inactive_user_and_emails_the_link(self):
        """A new user is inactive and is emailed a link, without which they can't sign in."""
        email = f"sign_up_{self.hash_suffix}@example.com"
        self.addCleanup(User.objects.filter(email=email).delete)
        request = self.request()
        with mock.patch.object(sign_in, "send_activation_email") as send_activation_email:
            user = sign_in.sign_up(request, email, PASSWORD)
        self.assertEqual(user.username, email)
        self.assertFalse(user.is_active)
        self.assertTrue(user.check_password(PASSWORD))
        send_activation_email.assert_called_once_with(request, user)
        self.assertIsNone(sign_in.sign_in_with_email(self.request(), email, PASSWORD))

    def test_awaits_activation(self):
        """``awaits_activation()`` is true only for the correct password of an inactive user who signed up with one."""
        self.assertFalse(sign_in.awaits_activation(self.email, PASSWORD))
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertTrue(sign_in.awaits_activation(self.email.upper(), PASSWORD))
        self.assertFalse(sign_in.awaits_activation(self.email, "wrong"))
        self.assertFalse(sign_in.awaits_activation("nobody@example.com", PASSWORD))
