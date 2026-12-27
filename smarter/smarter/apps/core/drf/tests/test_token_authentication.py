"""Test the authentication of a request by its API key, :mod:`smarter.apps.core.platform.api.token_authentication`."""

import time
from unittest.mock import PropertyMock, patch

from django.test import RequestFactory
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.platform.api.token_authentication import (
    AUTHENTICATED_TOKEN_ATTRIBUTE,
    SmarterAddressRefused,
    SmarterScopedKeyRefused,
    SmarterTokenAuthentication,
    SmarterTokenAuthenticationError,
    authenticated_api_key,
)
from smarter.common.conf.settings import Settings


class TestSmarterTokenAuthentication(TestAccountMixin):
    """
    Test which API keys authenticate a request, and how often a key is checked and its use recorded.

    An inactive key is refused. A key that is limited to one resource is refused too, unless the authentication class
    allows such keys and leaves the check of the resource to its caller. Several layers may check the same request, so
    the result is stored on the request and the token is authenticated once. The key's last use is written at most once
    per ``LAST_USED_RESOLUTION``.

    :meth:`setUp` creates an active key of the account's admin.
    """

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
        """A second use of a key within ``LAST_USED_RESOLUTION`` doesn't change its last use."""
        token_key_bytes = self.token_key.encode()
        self.auth.authenticate_credentials(token_key_bytes)
        self.smarter_auth_token.refresh_from_db()
        first_use = self.smarter_auth_token.last_used_at
        self.assertIsNotNone(first_use)

        self.auth.authenticate_credentials(token_key_bytes)
        self.smarter_auth_token.refresh_from_db()
        self.assertEqual(self.smarter_auth_token.last_used_at, first_use)

    def test_authenticate_for_request_authenticates_once(self):
        """A request's token is authenticated once, even if several layers check it."""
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
        """``authenticate()`` stores its result on the request, for later checks."""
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
        """The right token of a deactivated key is refused, because the key isn't active."""
        self.smarter_auth_token.is_active = False
        self.smarter_auth_token.save()
        token_key_bytes = self.token_key.encode()
        with self.assertRaisesRegex(AuthenticationFailed, "Api key is not activated"):
            self.auth.authenticate_credentials(token_key_bytes)

    def test_authenticate_credentials_requires_bytes(self):
        """A token that isn't bytes is refused before the key is looked up."""
        with self.assertRaisesRegex(AuthenticationFailed, "Expected bytes"):
            # a str, deliberately: the type check is what's tested
            self.auth.authenticate_credentials(self.token_key)  # type: ignore[arg-type]

    def test_smarter_token_authentication_error_message(self):
        err = SmarterTokenAuthenticationError()
        self.assertEqual(err.get_formatted_err_message, "Smarter Token Authentication error")

    def test_scoped_key_is_refused(self):
        """A key that is limited to one resource doesn't authenticate the rest of the API."""
        self.smarter_auth_token.resource_scope = "proxy-abcd"
        self.smarter_auth_token.save()
        with self.assertRaises(SmarterScopedKeyRefused):
            self.auth.authenticate_credentials(self.token_key.encode())

    def test_scoped_key_authenticates_where_allowed(self):
        """A class that allows scoped keys authenticates one, and its caller checks the resource."""

        class ScopedAuthentication(SmarterTokenAuthentication):
            """
            An authentication that allows keys that are limited to one resource.

            It only sets ``allow_scoped``, as the authentication of a view that serves one resource would.
            """

            allow_scoped = True

        self.smarter_auth_token.resource_scope = "proxy-abcd"
        self.smarter_auth_token.save()
        user, api_key = ScopedAuthentication().authenticate_credentials(self.token_key.encode())
        self.assertEqual(user, self.admin_user)
        self.assertTrue(api_key.allows("proxy-abcd"))
        self.assertFalse(api_key.allows("proxy-efgh"))

    def test_remembered_scoped_key_is_refused(self):
        """A scoped key that is stored on the request is still refused where scoped keys aren't allowed."""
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
        """The key of a request comes from ``request.auth`` or from the stored result, and is None without either."""
        self.assertIsNone(authenticated_api_key(None))
        request = RequestFactory().get("/api/v1/cli/whoami/")
        self.assertIsNone(authenticated_api_key(request))
        setattr(request, AUTHENTICATED_TOKEN_ATTRIBUTE, (b"token", self.admin_user, self.smarter_auth_token))
        self.assertEqual(authenticated_api_key(request), self.smarter_auth_token)
        drf_request = Request(RequestFactory().get("/api/v1/cli/whoami/"))
        drf_request.auth = self.smarter_auth_token
        self.assertEqual(authenticated_api_key(drf_request), self.smarter_auth_token)


CLIENT = "8.8.4.4"
"""A public client address.

Python counts the documentation ranges, e.g. 203.0.113.0/24, as private.
"""

OTHER_CLIENT = "13.32.0.7"
"""Another public address, outside the key's networks."""


class TestAllowedNetworks(TestAccountMixin):
    """
    Test that an API key with allowed networks authenticates only from those networks (#1303).

    A company can limit a key to its own servers, so that a stolen key doesn't work elsewhere. That is useful only if
    the caller can't choose the address that is checked. The address comes from ``X-Forwarded-For``, whose first entries
    a client can forge, so the tests cover which entry is used with and without a proxy, such as CloudFront, in front of
    the platform. A refusal is a 403, and is logged without the address, which is personal data.

    :meth:`setUp` creates a key with an IPv4 and an IPv6 network, and :meth:`authenticate` uses it from a given address.
    """

    smarter_auth_token: SmarterAuthToken

    def setUp(self):
        super().setUp()
        self.smarter_auth_token, self.token_key = SmarterAuthToken.objects.create(
            user_profile=self.user_profile,
            name=f"{self.name}_networks",
            user=self.admin_user,
            allowed_networks=["8.8.4.0/24", "2001:4860::/32"],
        )  # type: ignore

    def tearDown(self):
        self.smarter_auth_token.delete()
        super().tearDown()

    def authenticate(self, client_address):
        """
        Authenticate the test's key for a caller at an address.

        :param client_address: The caller's address, or None if it is unknown.
        :returns: The user and the key.
        """
        authentication = SmarterTokenAuthentication(client_address=client_address)
        retval = authentication.authenticate_credentials(self.token_key.encode())
        return retval

    def test_allowed(self):
        """An address in one of the key's networks authenticates, including an IPv4 address written as IPv6."""
        for address in (CLIENT, "2001:4860:4860::8888", f"::ffff:{CLIENT}"):
            with self.subTest(address=address):
                user, _ = self.authenticate(address)
                self.assertEqual(user, self.admin_user)

    def test_refused_before_use_is_recorded(self):
        """Another address, or an unknown one, is a 403, and isn't recorded as a use of the key."""
        for address in (OTHER_CLIENT, "2001:db8::1", None, "not-an-address"):
            with self.subTest(address=address):
                with self.assertRaises(SmarterAddressRefused) as refused:
                    self.authenticate(address)
                self.assertEqual(refused.exception.status_code, 403)
        self.smarter_auth_token.refresh_from_db()
        self.assertIsNone(self.smarter_auth_token.last_used_at)

    def test_a_key_without_networks_authenticates_from_anywhere(self):
        """A key without networks allows every address, and an unknown one."""
        self.smarter_auth_token.allowed_networks = []
        self.smarter_auth_token.save()
        for address in (OTHER_CLIENT, None):
            with self.subTest(address=address):
                user, _ = self.authenticate(address)
                self.assertEqual(user, self.admin_user)

    def test_request_address_without_a_proxy(self):
        """Without a proxy, the last public ``X-Forwarded-For`` entry or ``REMOTE_ADDR`` counts, not a forged one."""
        factory = RequestFactory()
        header = f"Token {self.token_key}"
        allowed = factory.get("/api/v1/cli/whoami/", HTTP_AUTHORIZATION=header, REMOTE_ADDR=CLIENT)
        user, _ = SmarterTokenAuthentication().authenticate(Request(allowed))  # type: ignore[misc]
        self.assertEqual(user, self.admin_user)
        # a client that writes an allowed address first, and comes from another, is refused.
        forged = factory.get("/api/v1/cli/whoami/", HTTP_AUTHORIZATION=header)
        forged.META["HTTP_X_FORWARDED_FOR"] = f"{CLIENT}, {OTHER_CLIENT}, 10.0.0.5"
        with self.assertRaises(SmarterAddressRefused):
            SmarterTokenAuthentication().authenticate(Request(forged))
        # nor does X-Real-IP, which a client can write too, count.
        real_ip = factory.get("/api/v1/cli/whoami/", HTTP_AUTHORIZATION=header, REMOTE_ADDR="10.0.0.5")
        real_ip.META["HTTP_X_REAL_IP"] = CLIENT
        with self.assertRaises(SmarterAddressRefused):
            SmarterTokenAuthentication().authenticate(Request(real_ip))

    def test_request_address_behind_a_trusted_proxy(self):
        """Behind CloudFront, the entry that CloudFront wrote counts, not one that the client wrote before it."""
        factory = RequestFactory()
        header = f"Token {self.token_key}"
        cloudfront = "13.32.0.9"
        with patch.object(
            Settings, "platform_trusted_proxy_depth", new_callable=PropertyMock, return_value=1, create=True
        ):
            allowed = factory.get("/api/v1/cli/whoami/", HTTP_AUTHORIZATION=header)
            allowed.META["HTTP_X_FORWARDED_FOR"] = f"{OTHER_CLIENT}, {CLIENT}, {cloudfront}, 10.0.0.5"
            user, _ = SmarterTokenAuthentication.authenticate_for_request(Request(allowed), self.token_key.encode())
            self.assertEqual(user, self.admin_user)
            forged = factory.get("/api/v1/cli/whoami/", HTTP_AUTHORIZATION=header)
            forged.META["HTTP_X_FORWARDED_FOR"] = f"{CLIENT}, {OTHER_CLIENT}, {cloudfront}, 10.0.0.5"
            with self.assertRaises(SmarterAddressRefused):
                SmarterTokenAuthentication.authenticate_for_request(Request(forged), self.token_key.encode())

    def test_refusal_is_logged_without_the_address(self):
        """The warning has the key's ``key_id``, and not the address."""
        with patch("smarter.apps.core.platform.api.token_authentication.logger") as logger:
            with self.assertRaises(SmarterAddressRefused):
                self.authenticate(OTHER_CLIENT)
        template, *args = logger.warning.call_args.args
        line = template % tuple(args)
        self.assertIn(str(self.smarter_auth_token.key_id), line)
        self.assertNotIn(OTHER_CLIENT, line)
