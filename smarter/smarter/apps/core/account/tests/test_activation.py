"""Test account activation by email, :mod:`smarter.apps.core.account.auth.activation`."""

from http import HTTPStatus
from unittest import mock

from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpResponse
from django.test import RequestFactory
from django.utils import timezone

from smarter.apps.core.account.auth import activation, email_links, password_reset
from smarter.apps.core.account.models import User, UserProfile

from .mixins import TestAccountMixin

PASSWORD = "Correct-Horse-Battery-9"


class TestActivation(TestAccountMixin):
    """
    Test the activation link: who is sent one, its email, and activating the user with it.

    A link works once and signs the user in. Only an inactive user who signed up with a password may activate by email;
    one who signed up through a social account waits for an administrator. :meth:`setUp` patches the infrastructure
    email service and creates an inactive user, and :meth:`link_parts` makes a new link for them.
    """

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(activation, "infrastructure")
        self.infrastructure = patcher.start()
        self.addCleanup(patcher.stop)
        self.email = f"activation_{self.hash_suffix}@example.com"
        self.user = User.objects.create_user(self.email, email=self.email, password=PASSWORD, is_active=False)
        self.addCleanup(User.objects.filter(pk=self.user.pk).delete)

    def request(self):
        """Return a request with a session, to which ``activate()`` signs the user in."""
        request = RequestFactory().post("/", HTTP_HOST="testserver")
        SessionMiddleware(lambda r: HttpResponse()).process_request(request)
        return request

    def link_parts(self) -> tuple[str, str]:
        """Return the uidb64 and the token of a new activation link for the user."""
        link = activation.activation_link(self.request(), self.user)
        self.assertIn("/account/activate/", link)
        _, uidb64, token, _ = link.rsplit("/", 3)
        return uidb64, token

    def test_can_activate_by_email(self):
        """Only an inactive user who has a password can, not one who signed up through a social account."""
        self.assertTrue(activation.can_activate_by_email(self.user))
        self.assertFalse(activation.can_activate_by_email(self.non_admin_user))
        social_user = User(username="social", email="social@example.com", is_active=False)
        social_user.set_unusable_password()
        self.assertFalse(activation.can_activate_by_email(social_user))

    def test_email(self):
        """The email has the link and is sent to the user, without a blind copy to the administrator."""
        activation.send_activation_email(self.request(), self.user)
        kwargs = self.infrastructure.email.send_email.call_args.kwargs
        self.assertEqual(kwargs["to"], self.email)
        self.assertFalse(kwargs["bcc_admin"])
        self.assertIn("/account/activate/", kwargs["body"])

    def test_resend(self):
        """A new link goes only to an inactive user who may activate by email."""
        self.assertTrue(activation.resend_activation_email(self.request(), self.email.upper()))
        self.assertFalse(activation.resend_activation_email(self.request(), "nobody@example.com"))
        self.assertFalse(activation.resend_activation_email(self.request(), self.non_admin_user.email))
        self.infrastructure.email.send_email.assert_called_once()

    def test_email_that_cannot_render(self):
        """A template that fails to render raises, and sends nothing."""
        failed = HttpResponse(status=HTTPStatus.INTERNAL_SERVER_ERROR)
        with mock.patch.object(email_links.SmarterView, "render_clean_html", return_value=failed):
            with self.assertRaises(RuntimeError):
                activation.send_activation_email(self.request(), self.user)
        self.infrastructure.email.send_email.assert_not_called()

    def test_activate(self):
        """The link activates the user and signs them in, once."""
        uidb64, token = self.link_parts()
        request = self.request()
        user = activation.activate(request, uidb64, token)
        self.assertEqual(user.pk, self.user.pk)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(request.session["_auth_user_id"], str(self.user.pk))
        # signing in changed the user's last sign-in, which the token hashes.
        with self.assertRaises(email_links.EmailLinkError) as raised:
            activation.activate(self.request(), uidb64, token)
        self.assertEqual(raised.exception.status, HTTPStatus.BAD_REQUEST)

    def test_deactivated_after_signing_in(self):
        """A user who once signed in, and was then deactivated, can neither get a new link nor use one."""
        self.user.last_login = timezone.now()
        self.user.save(update_fields=["last_login"])
        self.assert_cannot_activate()

    def test_deactivated_before_signing_in(self):
        """A user whom an administrator added and deactivated can't activate, though they never signed in."""
        profile = UserProfile.objects.create(name=self.email, user=self.user, account=self.account, is_test=True)
        self.addCleanup(UserProfile.objects.filter(pk=profile.pk).delete)
        self.assert_cannot_activate()

    def assert_cannot_activate(self):
        """Assert that neither an activation link nor a password reset link activates the user."""
        self.assertFalse(activation.can_activate_by_email(self.user))
        self.assertFalse(activation.resend_activation_email(self.request(), self.email))
        self.infrastructure.email.send_email.assert_not_called()
        reset_link = password_reset.password_reset_link(self.request(), self.user)
        _, uidb64, token, _ = reset_link.rsplit("/", 3)
        for parts in (self.link_parts(), (uidb64, token)):
            request = self.request()
            with self.assertRaises(email_links.EmailLinkError) as raised:
                activation.activate(request, *parts)
            self.assertEqual(raised.exception.status, HTTPStatus.FORBIDDEN)
            self.assertNotIn("_auth_user_id", request.session)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_bad_link(self):
        with self.assertRaises(email_links.EmailLinkError):
            activation.activate(self.request(), "bm90LWEtdXNlcg", "not-a-token")
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
