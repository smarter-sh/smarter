"""
Test the API key middleware with its waffle switch on, :mod:`smarter.apps.core.drf.middleware`.

The middleware does nothing while the ``ENABLE_MIDDLEWARE_SMARTER_TOKEN_AUTH`` switch is off, so these tests turn it on,
and authenticate requests with real tokens.
"""

import asyncio
import inspect
from datetime import timedelta
from http import HTTPStatus
from unittest.mock import MagicMock, patch

from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpResponse
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.request import Request

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.core.drf.middleware import SmarterTokenAuthenticationMiddleware
from smarter.apps.core.platform.api.token_authentication import (
    SmarterAnonymousUser,
    SmarterTokenAuthentication,
)
from smarter.lib.django import waffle
from smarter.lib.unittest.narrowing import http_response

MODULE = "smarter.apps.core.drf.middleware"
AUTHENTICATION = "smarter.apps.core.platform.api.token_authentication"
API_PATH = "/api/v1/cli/whoami/"


class TestSmarterTokenAuthenticationMiddlewareEnabled(ApiV1TestBase):
    """
    Test how the middleware authenticates a request, and what it returns if that fails.

    A valid token makes its owner the request's user, for that request only: a program doesn't sign in, so no session is
    started and ``last_login`` doesn't change. The token is authenticated once per request, even if Django REST
    Framework checks it again. An invalid token is a 401, and the view isn't called.

    :meth:`setUp` patches the waffle switch on, and gives the middleware a view that returns ``ok``, so a test can
    recognize a request that reached it. :meth:`request` builds a request with an ``Authorization`` header.
    """

    def setUp(self):
        super().setUp()
        original = waffle.switch_is_active
        patcher = patch(
            "smarter.lib.django.waffle.switch_is_active",
            side_effect=lambda name: name == waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SMARTER_TOKEN_AUTH
            or original(name),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.middleware = SmarterTokenAuthenticationMiddleware(lambda request: HttpResponse("ok"))
        self.factory = RequestFactory()

    def request(self, path: str = API_PATH, authorization: str | None = None):
        request = self.factory.post(path, HTTP_HOST="localhost:9357")
        if authorization is not None:
            request.META["HTTP_AUTHORIZATION"] = authorization
        SessionMiddleware(lambda r: None).process_request(request)  # type: ignore[arg-type]
        return request

    def test_valid_token(self):
        """Test that a valid token makes its owner the request's user, and sends the success signal once."""
        request = self.request(authorization=f"Token {self.token_key}")
        with patch(f"{AUTHENTICATION}.smarter_token_authentication_success") as success:
            response = http_response(self.middleware(request))
        self.assertEqual(response.content, b"ok")
        self.assertEqual(request.user, self.admin_user)
        success.send.assert_called_once()

    def test_valid_token_does_not_log_the_user_in(self):
        """A valid token starts no session, and leaves the user's ``last_login`` unchanged."""
        self.admin_user.refresh_from_db()
        last_login = self.admin_user.last_login
        request = self.request(authorization=f"Token {self.token_key}")
        session_key = request.session.session_key
        self.middleware(request)
        self.admin_user.refresh_from_db()
        self.assertEqual(self.admin_user.last_login, last_login)
        self.assertEqual(request.session.session_key, session_key)
        self.assertNotIn("_auth_user_id", request.session)
        self.assertEqual(asyncio.run(request.auser()), self.admin_user)

    def test_the_token_is_authenticated_once_per_request(self):
        """Django REST Framework's later check of the token reuses the middleware's result."""
        request = self.request(authorization=f"Token {self.token_key}")
        self.middleware(request)
        with patch.object(SmarterTokenAuthentication, "authenticate_credentials") as authenticate_credentials:
            result = SmarterTokenAuthentication().authenticate(Request(request))
        authenticate_credentials.assert_not_called()
        assert result is not None
        user, _ = result
        self.assertEqual(user, self.admin_user)

    def test_invalid_token(self):
        """Test that an invalid token is a 401, and sends the failure signal once."""
        with patch(f"{AUTHENTICATION}.smarter_token_authentication_failure") as failure:
            response = http_response(self.middleware(self.request(authorization="Token not-a-valid-token")))
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED)
        failure.send.assert_called_once()

    def test_requests_that_are_passed_through(self):
        """A url outside the API, and a request without a valid ``Token`` header, reach the view."""
        cases = [
            self.request("/dashboard/", authorization=f"Token {self.token_key}"),
            self.request(),
            self.request(authorization="Bearer abc"),
            self.request(authorization="Token"),
            self.request(authorization="Token a b"),
        ]
        for request in cases:
            with self.subTest(authorization=request.META.get("HTTP_AUTHORIZATION")):
                self.assertEqual(http_response(self.middleware(request)).content, b"ok")

    def test_already_authenticated(self):
        request = self.request(authorization="Token not-a-valid-token")
        request.auth = "already"
        self.assertEqual(http_response(self.middleware(request)).content, b"ok")

    def test_switch_off(self):
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=False):
            response = http_response(self.middleware(self.request(authorization="Token not-a-valid-token")))
            self.assertEqual(response.content, b"ok")

    def test_amnesty(self):
        response = http_response(self.middleware(self.request("/healthz/", authorization="Token x")))
        self.assertEqual(response.content, b"ok")

    def test_async(self):
        """Test that the asynchronous middleware authenticates, and returns the view's response, not a coroutine."""

        async def get_response(request):
            return HttpResponse("async ok")

        middleware = SmarterTokenAuthenticationMiddleware(get_response)
        request = self.request(authorization=f"Token {self.token_key}")
        pending = middleware(request)
        assert inspect.isawaitable(pending)
        response = http_response(asyncio.run(pending))
        self.assertEqual(response.content, b"async ok")
        self.assertEqual(request.user, self.admin_user)

    def test_authenticate_request_errors(self):
        """Test that a request for which the authentication returns no user is refused."""
        from rest_framework.exceptions import (  # pylint: disable=import-outside-toplevel
            AuthenticationFailed,
        )

        for result in (None, (None, "auth")):
            with (
                self.subTest(result=result),
                patch(f"{MODULE}.SmarterTokenAuthentication.authenticate", return_value=result),
            ):
                with self.assertRaises(AuthenticationFailed):
                    SmarterTokenAuthenticationMiddleware.authenticate_request(self.request())

    def test_validate_token_lifetime(self):
        """Test that a key that is too old or unknown is logged, and that an object without a digest is ignored."""
        with patch(f"{MODULE}.logger") as logger:
            # deliberately not an api key, which is ignored
            self.middleware.validate_token_lifetime(user=self.admin_user, auth_obj=object())  # type: ignore[arg-type]
            logger.warning.assert_not_called()
            self.middleware.validate_token_lifetime(user=self.admin_user, auth_obj=MagicMock(digest="not-a-digest"))
            self.assertEqual(logger.warning.call_count, 1)
            self.middleware.validate_token_lifetime(user=self.admin_user, auth_obj=self.token_record)
            self.assertEqual(logger.warning.call_count, 1)
            self.token_record.created = timezone.now() - timedelta(days=10000)
            self.token_record.save()
            self.middleware.validate_token_lifetime(user=self.admin_user, auth_obj=self.token_record)
            self.assertEqual(logger.warning.call_count, 2)

    def test_helpers(self):
        self.assertTrue(SmarterTokenAuthenticationMiddleware.is_api_request("http://localhost:9357/api/v1/"))
        self.assertEqual(SmarterTokenAuthenticationMiddleware.get_auth_prefix(), "Token")
        self.assertEqual(self.middleware.extract_token("token abc"), "abc")
        self.assertIsNone(self.middleware.extract_token(""))
        request = MagicMock(spec=["path"])
        self.assertIsInstance(
            SmarterTokenAuthenticationMiddleware.ensure_request_user(request).user, SmarterAnonymousUser
        )
        for header in (b"Token a", "Token a", memoryview(b"Token a"), 42):
            with self.subTest(header=header), patch(f"{MODULE}.get_authorization_header", return_value=header):
                self.assertEqual(
                    SmarterTokenAuthenticationMiddleware.get_authorization_header(self.request()),
                    "" if header == 42 else "Token a",
                )
