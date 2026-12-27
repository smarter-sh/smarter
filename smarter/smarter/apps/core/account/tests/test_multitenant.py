"""
Test the check of a user's subscription at sign-in, :mod:`smarter.apps.core.account.auth.multitenant`.

The subscription status API is never called, because ``requests.get`` is patched.
"""

from http import HTTPStatus
from unittest.mock import MagicMock, patch

from django.contrib.auth import SESSION_KEY
from django.core.exceptions import PermissionDenied
from django.test import Client, RequestFactory, override_settings
from pydantic import SecretStr
from requests.exceptions import (
    HTTPError,
    RequestException,
    Timeout,
    TooManyRedirects,
)

from smarter.apps.core.account.auth.multitenant import (
    DjangoModelBackendMultitenant,
    GithubOAuth2Multitenant,
    GoogleOAuth2Multitenant,
    InactiveSubscriptionError,
    email_or_none,
    subscription_status_code,
    subscription_status_headers,
    verify_payment_status,
)
from smarter.apps.core.account.models import AccountContact, User
from smarter.common.const import SmarterEnvironments

from .mixins import TestAccountMixin

MODULE = "smarter.apps.core.account.auth.multitenant"
SIGN_IN_MODULE = "smarter.apps.core.account.auth.sign_in"
GOOGLE_BACKEND = "social_core.backends.google.GoogleOAuth2"
MULTITENANT_BACKENDS = [
    f"{MODULE}.GoogleOAuth2Multitenant",
    f"{MODULE}.GithubOAuth2Multitenant",
    f"{MODULE}.DjangoModelBackendMultitenant",
]
PASSWORD = "Correct-Horse-Battery-9"


def verify(username: str, email=None) -> bool:
    """Clear the cached answer for the user, and return verify_payment_status()."""
    subscription_status_code.invalidate(username, email)  # type: ignore[attr-defined]
    return verify_payment_status(username, email)


def logged_text(logger: MagicMock) -> str:
    """
    Return the arguments of every call to a patched logger, as one string.

    :param logger: The patched logger.
    :returns: The arguments, each as a string, joined with spaces.
    """
    arguments = []
    for logger_call in logger.mock_calls:
        for argument in logger_call.args:
            arguments.append(str(argument))
    return " ".join(arguments)


class TestVerifyPaymentStatus(TestAccountMixin):
    """
    Test verify_payment_status(), which decides whether a user's subscription is active.

    A superuser passes without a request, and so does everyone while multitenant authentication is off. If the status
    API fails, the user is allowed to sign in, and the failure isn't cached. An answer is cached by username and email
    address, and the log never names the user. :meth:`setUp` turns the switch on, and :func:`verify` calls the function
    without the cached answer.
    """

    def setUp(self):
        super().setUp()
        patcher = patch(f"{MODULE}.switch_is_active", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_superuser(self):
        """A superuser passes without a request, and isn't named in the log."""
        with patch(f"{MODULE}.requests.get") as get, patch(f"{MODULE}.logger") as logger:
            self.assertTrue(verify(self.admin_user.username))
        get.assert_not_called()
        logger.info.assert_called_once()
        self.assertNotIn(self.admin_user.username, logged_text(logger))

    def test_switch_off(self):
        """While multitenant authentication is off, everyone passes without a request, and isn't named in the log."""
        with (
            patch(f"{MODULE}.switch_is_active", return_value=False),
            patch(f"{MODULE}.requests.get") as get,
            patch(f"{MODULE}.logger") as logger,
        ):
            self.assertTrue(verify(self.non_admin_user.username))
        get.assert_not_called()
        logger.info.assert_called_once()
        self.assertNotIn(self.non_admin_user.username, logged_text(logger))

    def test_status(self):
        for status, expected in ((HTTPStatus.OK, True), (HTTPStatus.PAYMENT_REQUIRED, False)):
            with (
                self.subTest(status=status),
                patch(f"{MODULE}.requests.get", return_value=MagicMock(status_code=status)) as get,
            ):
                self.assertEqual(verify(self.non_admin_user.username), expected)
            self.assertEqual(get.call_args.kwargs["headers"]["X-Client-Username"], self.non_admin_user.username)

    def test_the_email_is_sent_and_is_part_of_the_cache_key(self):
        """The same username with another email address is a separate request."""
        username = self.non_admin_user.username
        email = "someone@example.com"
        subscription_status_code.invalidate(username, email)  # type: ignore[attr-defined]
        subscription_status_code.invalidate(username, "someone.else@example.com")  # type: ignore[attr-defined]
        with patch(f"{MODULE}.requests.get", return_value=MagicMock(status_code=HTTPStatus.OK)) as get:
            self.assertTrue(verify_payment_status(username, email))
            self.assertTrue(verify_payment_status(username, email))
            self.assertTrue(verify_payment_status(username, "someone.else@example.com"))
        self.assertEqual(get.call_count, 2)
        self.assertEqual(get.call_args_list[0].kwargs["headers"]["X-Client-Email"], email)
        subscription_status_code.invalidate(username, email)  # type: ignore[attr-defined]
        subscription_status_code.invalidate(username, "someone.else@example.com")  # type: ignore[attr-defined]

    def test_server_errors_fail_open(self):
        """A 5xx of the status api is a failure, not an inactive subscription."""
        with patch(f"{MODULE}.requests.get", return_value=MagicMock(status_code=HTTPStatus.BAD_GATEWAY)):
            self.assertTrue(verify(self.non_admin_user.username))

    def test_a_failure_is_not_cached(self):
        """After a failure, the next sign-in requests the status again."""
        username = self.non_admin_user.username
        subscription_status_code.invalidate(username)  # type: ignore[attr-defined]
        with patch(f"{MODULE}.requests.get", side_effect=Timeout()):
            self.assertTrue(verify_payment_status(username))
        with patch(f"{MODULE}.requests.get", return_value=MagicMock(status_code=HTTPStatus.PAYMENT_REQUIRED)) as get:
            self.assertFalse(verify_payment_status(username))
            self.assertFalse(verify_payment_status(username))
        get.assert_called_once()
        subscription_status_code.invalidate(username)  # type: ignore[attr-defined]

    def test_the_switch_is_never_cached(self):
        """Turning multitenant authentication off applies to the next sign-in, whatever the status API returned."""
        username = self.non_admin_user.username
        subscription_status_code.invalidate(username)  # type: ignore[attr-defined]
        with patch(f"{MODULE}.requests.get", return_value=MagicMock(status_code=HTTPStatus.PAYMENT_REQUIRED)):
            self.assertFalse(verify_payment_status(username))
        with patch(f"{MODULE}.switch_is_active", return_value=False):
            self.assertTrue(verify_payment_status(username))
        subscription_status_code.invalidate(username)  # type: ignore[attr-defined]

    def test_errors_fail_open(self):
        for error in (Timeout(), HTTPError(), ConnectionError(), TooManyRedirects(), RequestException(), ValueError()):
            with self.subTest(error=type(error).__name__), patch(f"{MODULE}.requests.get", side_effect=error):
                self.assertTrue(verify(self.non_admin_user.username))


class TestSubscriptionStatusHeaders(TestAccountMixin):
    """
    Test the headers of the request to the subscription status API.

    They hold the platform's key and the user's identity. A header without a value is left out. The settings are patched
    to have a key or none.
    """

    def test_with_a_platform_key(self):
        """The key goes in the Authorization header, with the Platform scheme."""
        with patch(f"{MODULE}.smarter_settings") as settings:
            settings.account_manager_api_key = SecretStr("the-platform-key")
            settings.environment_platform_domain = "alpha.platform.example.com"
            headers = subscription_status_headers("someone", "someone@example.com")
        self.assertEqual(headers["Authorization"], "Platform the-platform-key")
        self.assertEqual(headers["X-Client-Username"], "someone")
        self.assertEqual(headers["X-Client-Email"], "someone@example.com")
        self.assertEqual(headers["X-Client-Domain"], "alpha.platform.example.com")

    def test_without_a_platform_key_or_email(self):
        """Without a key or an email address, those headers are left out."""
        with patch(f"{MODULE}.smarter_settings") as settings:
            settings.account_manager_api_key = None
            headers = subscription_status_headers("someone", None)
        self.assertNotIn("Authorization", headers)
        self.assertNotIn("X-Client-Email", headers)

    def test_email_or_none(self):
        """An email address is stripped; a blank one, or none, is None."""
        self.assertEqual(email_or_none(" someone@example.com "), "someone@example.com")
        for value in (None, "", "   ", 42):
            with self.subTest(value=value):
                self.assertIsNone(email_or_none(value))


class TestMultitenantBackends(TestAccountMixin):
    """
    Test that the sign-in backends refuse a user whose subscription isn't active.

    The Google and GitHub backends raise InactiveSubscriptionError, and the password backend PermissionDenied. GitHub
    sign-ins are allowed in a local environment. ``verify_payment_status()`` and each backend's parent method are
    patched, and :meth:`backend` creates a backend with a request and an empty session.
    """

    def backend(self, backend_class):
        strategy = MagicMock()
        strategy.request = RequestFactory().get("/")
        strategy.request.session = {}
        return backend_class(strategy=strategy)

    def test_oauth2_backends(self):
        details = {"username": "someone", "email": "someone@example.com"}
        for backend_class, parent in (
            (GoogleOAuth2Multitenant, "social_core.backends.google.GoogleOAuth2.get_user_details"),
            (GithubOAuth2Multitenant, "social_core.backends.github.GithubOAuth2.get_user_details"),
        ):
            with self.subTest(backend=backend_class.__name__):
                backend = self.backend(backend_class)
                with patch(parent, return_value=details):
                    with patch(f"{MODULE}.verify_payment_status", return_value=True) as verify_status:
                        self.assertEqual(backend.get_user_details({}), details)
                    verify_status.assert_called_once_with("someone", "someone@example.com")
                    with (
                        patch(f"{MODULE}.verify_payment_status", return_value=False),
                        patch(f"{MODULE}.smarter_settings", MagicMock(environment=SmarterEnvironments.PROD)),
                        self.assertRaises(InactiveSubscriptionError),
                    ):
                        backend.get_user_details({})
                with patch(parent, return_value=None):
                    self.assertIsNone(backend.get_user_details({}))
                with patch(parent, return_value="not a dict"):
                    self.assertEqual(backend.get_user_details({}), "not a dict")

    def test_github_local_environment(self):
        """Test that github logins aren't refused in a local environment."""
        backend = self.backend(GithubOAuth2Multitenant)
        details = {"username": "someone"}
        with (
            patch("social_core.backends.github.GithubOAuth2.get_user_details", return_value=details),
            patch(f"{MODULE}.verify_payment_status", return_value=False),
            patch(f"{MODULE}.smarter_settings", MagicMock(environment=SmarterEnvironments.LOCAL)),
        ):
            self.assertEqual(backend.get_user_details({}), details)

    def test_model_backend(self):
        """The password backend returns an active user, and refuses one whose subscription is inactive."""
        backend = DjangoModelBackendMultitenant()
        request = RequestFactory().post("/")
        with patch("django.contrib.auth.backends.ModelBackend.authenticate", return_value=self.non_admin_user):
            with patch(f"{MODULE}.verify_payment_status", return_value=True) as verify_status:
                self.assertEqual(backend.authenticate(request, username="u", password="p"), self.non_admin_user)
            # the authenticated user's username and email, whatever the caller passed as username.
            verify_status.assert_called_once_with(self.non_admin_user.get_username(), self.non_admin_user.email)
            with (
                patch(f"{MODULE}.verify_payment_status", return_value=False),
                patch(f"{MODULE}.messages") as messages,
            ):
                with self.assertRaises(PermissionDenied):
                    backend.authenticate(request, username="u", password="p")
                messages.error.assert_called_once()
                # without a request, there is nobody to show the message to.
                with self.assertRaises(PermissionDenied):
                    backend.authenticate(None, username="u", password="p")
                messages.error.assert_called_once()
        with patch("django.contrib.auth.backends.ModelBackend.authenticate", return_value=None):
            self.assertIsNone(backend.authenticate(request, username="u", password="p"))


class TestInactiveSubscriptionSignIn(TestAccountMixin):
    """
    Test the whole sign-in of a hosted platform's user whose subscription is inactive, through the platform's urls.

    Neither a password nor Google signs the user in. Both explain why, and lead to ``/account/inactive/``. The Account
    Manager's answer and Google's responses are patched: everything between them is the platform's own.
    """

    def setUp(self):
        super().setUp()
        self.email = f"inactive_subscription_{self.hash_suffix}@example.com"
        self.user = User.objects.create_user(self.email, email=self.email, password=PASSWORD)
        self.addCleanup(User.objects.filter(email=self.email).delete)
        # signing in makes the user a contact of the default account, which outlives the user.
        self.addCleanup(AccountContact.objects.filter(email=self.email).delete)
        # Django's override_settings can decorate only Django's own test cases, so it is enabled here.
        settings_override = override_settings(AUTHENTICATION_BACKENDS=MULTITENANT_BACKENDS)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        # the sign-in api is rate limited by address: this one is used by no other test.
        self.client = Client(REMOTE_ADDR="203.0.113.77")
        for module in (MODULE, SIGN_IN_MODULE):
            switch_patcher = patch(f"{module}.switch_is_active", return_value=True)
            switch_patcher.start()
            self.addCleanup(switch_patcher.stop)
        # social_core remembers the backends that it loaded, which are those of the platform's own settings.
        backends_patcher = patch.dict("social_core.backends.utils.BACKENDSCACHE", clear=True)
        backends_patcher.start()
        self.addCleanup(backends_patcher.stop)

    def account_manager(self, status: HTTPStatus):
        """Patch the Account Manager's answer about the user's subscription."""
        for email in (None, self.email):
            for username in (self.email, self.email.split("@", maxsplit=1)[0]):
                subscription_status_code.invalidate(username, email)  # type: ignore[attr-defined]
        return patch(f"{MODULE}.requests.get", return_value=MagicMock(status_code=status))

    def is_signed_in(self) -> bool:
        """Return whether the client's session has a user."""
        return SESSION_KEY in self.client.session

    def sign_in_with_password(self, password: str):
        """Send the sign-in page's request."""
        body = {"email": self.email, "password": password}
        return self.client.post("/api/web/account/login/", body, content_type="application/json")

    def sign_in_with_google(self):
        """Return from Google's consent page to the platform, as the browser does."""
        session = self.client.session
        session["google-oauth2_state"] = "the-state"
        session.save()
        profile = {"sub": "1234567890", "email": self.email, "given_name": "Ada", "family_name": "Lovelace"}
        with (
            patch(f"{GOOGLE_BACKEND}.request_access_token", return_value={"access_token": "a-token"}),
            patch(f"{GOOGLE_BACKEND}.user_data", return_value=profile),
        ):
            return self.client.get("/social-auth/complete/google-oauth2/", {"state": "the-state", "code": "the-code"})

    def test_password(self):
        """The right password gets a 403 that says why, with which the sign-in page links to the inactive page."""
        with self.account_manager(HTTPStatus.PAYMENT_REQUIRED):
            response = self.sign_in_with_password(PASSWORD)
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        self.assertEqual(
            response.json()["detail"],
            "Your subscription is not active. Please check the status of your account.",
        )
        self.assertFalse(self.is_signed_in())

    def test_wrong_password_does_not_reveal_the_subscription(self):
        """A wrong password gets the same answer as for any other user."""
        with self.account_manager(HTTPStatus.PAYMENT_REQUIRED) as get:
            response = self.sign_in_with_password("wrong")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(response.json()["detail"], "Email and/or password do not match.")
        get.assert_not_called()

    def test_password_with_an_active_subscription(self):
        with self.account_manager(HTTPStatus.OK):
            response = self.sign_in_with_password(PASSWORD)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTrue(self.is_signed_in())

    def test_google(self):
        """Google's user is redirected to the inactive page, and their user isn't changed."""
        with self.account_manager(HTTPStatus.PAYMENT_REQUIRED):
            response = self.sign_in_with_google()
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response["Location"], "/account/inactive/")
        self.assertFalse(self.is_signed_in())
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "")

    def test_google_with_an_active_subscription(self):
        """The same request signs the user in while the subscription is active."""
        with self.account_manager(HTTPStatus.OK):
            response = self.sign_in_with_google()
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertNotEqual(response["Location"], "/account/inactive/")
        self.assertTrue(self.is_signed_in())
