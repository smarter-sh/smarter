"""Test SmarterTokenAuthentication class."""

import time
from unittest.mock import patch

from django.test import RequestFactory
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.lib.drf.models import SmarterAuthToken
from smarter.lib.drf.token_authentication import (
    AUTHENTICATED_TOKEN_ATTRIBUTE,
    SmarterScopedKeyRefused,
    SmarterTokenAuthentication,
    SmarterTokenAuthenticationError,
    authenticated_api_key,
)


class TestSmarterTokenAuthentication(TestAccountMixin):
    """Test the SmarterTokenAuthentication class."""

    smarter_auth_token: SmarterAuthToken

    def setUp(self):
        super().setUp()
        self.auth = SmarterTokenAuthentication()
        self.smarter_auth_token, self.token_key = SmarterAuthToken.objects.create(
            user_profile=self.user_profile,
            name=self.name,
            user=self.admin_user,
            description="TestSmarterTokenAuthenticationMiddleware() test description",
        )  # type: ignore

    def tearDown(self):
        super().tearDown()
        self.smarter_auth_token.delete()

    def test_authenticate_credentials_active_token(self):
        start_time = timezone.now()
        token_key_bytes = self.token_key.encode()
        authenticated_user, self.smarter_auth_token = self.auth.authenticate_credentials(token_key_bytes)
        # Simulate some processing time to avoid a race condition with the
        # Django signal that updates last_used_at
        time.sleep(1)
        self.smarter_auth_token.refresh_from_db()
        self.assertTrue(authenticated_user.is_authenticated)
        self.assertTrue(self.smarter_auth_token.is_active)
        self.assertEqual((authenticated_user, self.smarter_auth_token), (self.admin_user, self.smarter_auth_token))
        last_used_at = self.smarter_auth_token.last_used_at
        assert last_used_at is not None
        self.assertLess(start_time, last_used_at)

    def test_last_used_at_is_written_at_most_once_per_resolution(self):
        """A key used twice within LAST_USED_RESOLUTION is written once, not on every request."""
        token_key_bytes = self.token_key.encode()
        self.auth.authenticate_credentials(token_key_bytes)
        self.smarter_auth_token.refresh_from_db()
        first_use = self.smarter_auth_token.last_used_at
        self.assertIsNotNone(first_use)

        self.auth.authenticate_credentials(token_key_bytes)
        self.smarter_auth_token.refresh_from_db()
        self.assertEqual(self.smarter_auth_token.last_used_at, first_use)

    def test_authenticate_for_request_authenticates_once(self):
        """The same request's token is authenticated once, however many layers ask."""
        request = RequestFactory().get("/api/v1/cli/whoami/")
        token_key_bytes = self.token_key.encode()
        with patch.object(
            SmarterTokenAuthentication,
            "authenticate_credentials",
            return_value=(self.admin_user, self.smarter_auth_token),
        ) as authenticate_credentials:
            first = SmarterTokenAuthentication.authenticate_for_request(request, token_key_bytes)
            second = SmarterTokenAuthentication.authenticate_for_request(Request(request), token_key_bytes)
        authenticate_credentials.assert_called_once()
        self.assertEqual(first, second)

    def test_a_different_token_is_authenticated_again(self):
        request = RequestFactory().get("/api/v1/cli/whoami/")
        SmarterTokenAuthentication.authenticate_for_request(request, self.token_key.encode())
        with self.assertRaises(AuthenticationFailed):
            SmarterTokenAuthentication.authenticate_for_request(request, b"not-a-valid-token")

    def test_without_a_request_nothing_is_remembered(self):
        token_key_bytes = self.token_key.encode()
        with patch.object(
            SmarterTokenAuthentication,
            "authenticate_credentials",
            return_value=(self.admin_user, self.smarter_auth_token),
        ) as authenticate_credentials:
            SmarterTokenAuthentication.authenticate_for_request(None, token_key_bytes)
            SmarterTokenAuthentication.authenticate_for_request(None, token_key_bytes)
        self.assertEqual(authenticate_credentials.call_count, 2)

    def test_authenticate_remembers_the_header_token(self):
        """DRF's authenticate() keeps its result for the request's later checks."""
        request = RequestFactory().get("/api/v1/cli/whoami/", HTTP_AUTHORIZATION=f"Token {self.token_key}")
        result = self.auth.authenticate(Request(request))
        assert result is not None
        user, _ = result
        self.assertEqual(user, self.admin_user)
        with patch.object(SmarterTokenAuthentication, "authenticate_credentials") as authenticate_credentials:
            # the Django request itself, on which the DRF Request's authentication is remembered
            again = self.auth.authenticate(request)  # type: ignore[arg-type]
        authenticate_credentials.assert_not_called()
        assert again is not None
        self.assertEqual(again[0], self.admin_user)

    def test_authenticate_without_a_token_header(self):
        request = RequestFactory().get("/api/v1/cli/whoami/")
        self.assertIsNone(self.auth.authenticate(Request(request)))

    def test_authenticate_credentials_inactive_token(self):
        """A valid key of a deactivated token is refused by the check that the key is active."""
        self.smarter_auth_token.is_active = False
        self.smarter_auth_token.save()
        token_key_bytes = self.token_key.encode()
        with self.assertRaisesRegex(AuthenticationFailed, "Api key is not activated"):
            self.auth.authenticate_credentials(token_key_bytes)

    def test_authenticate_credentials_requires_bytes(self):
        """A key that is not bytes, as the Authorization header's is, is refused before it is looked up."""
        with self.assertRaisesRegex(AuthenticationFailed, "Expected bytes"):
            # a str, deliberately: the type check is what's tested
            self.auth.authenticate_credentials(self.token_key)  # type: ignore[arg-type]

    def test_smarter_token_authentication_error_message(self):
        err = SmarterTokenAuthenticationError()
        self.assertEqual(err.get_formatted_err_message, "Smarter Token Authentication error")

    def test_scoped_key_is_refused(self):
        """A key scoped to one resource doesn't authenticate the rest of the api."""
        self.smarter_auth_token.resource_scope = "proxy-abcd"
        self.smarter_auth_token.save()
        with self.assertRaises(SmarterScopedKeyRefused):
            self.auth.authenticate_credentials(self.token_key.encode())

    def test_scoped_key_authenticates_where_allowed(self):
        """An authentication that allows scoped keys authenticates one, and leaves the scope to its caller."""

        class ScopedAuthentication(SmarterTokenAuthentication):
            allow_scoped = True

        self.smarter_auth_token.resource_scope = "proxy-abcd"
        self.smarter_auth_token.save()
        user, api_key = ScopedAuthentication().authenticate_credentials(self.token_key.encode())
        self.assertEqual(user, self.admin_user)
        self.assertTrue(api_key.allows("proxy-abcd"))
        self.assertFalse(api_key.allows("proxy-efgh"))

    def test_remembered_scoped_key_is_refused(self):
        """A scoped key remembered on the request is still refused where scoped keys don't authenticate."""
        self.smarter_auth_token.resource_scope = "proxy-abcd"
        self.smarter_auth_token.save()
        request = RequestFactory().get("/api/v1/cli/whoami/", HTTP_AUTHORIZATION=f"Token {self.token_key}")
        token = self.token_key.encode()
        SmarterTokenAuthentication.remember(request, token, self.admin_user, self.smarter_auth_token)
        with self.assertRaises(SmarterScopedKeyRefused):
            SmarterTokenAuthentication.authenticate_for_request(request, token)
        with self.assertRaises(SmarterScopedKeyRefused):
            self.auth.authenticate(Request(request))

    def test_authenticated_api_key(self):
        """The key that authenticated a request, from DRF's request.auth or the remembered authentication."""
        self.assertIsNone(authenticated_api_key(None))
        request = RequestFactory().get("/api/v1/cli/whoami/")
        self.assertIsNone(authenticated_api_key(request))
        setattr(request, AUTHENTICATED_TOKEN_ATTRIBUTE, (b"token", self.admin_user, self.smarter_auth_token))
        self.assertEqual(authenticated_api_key(request), self.smarter_auth_token)
        drf_request = Request(RequestFactory().get("/api/v1/cli/whoami/"))
        drf_request.auth = self.smarter_auth_token
        self.assertEqual(authenticated_api_key(drf_request), self.smarter_auth_token)
