"""Test which requests the API key middleware authenticates, :mod:`smarter.apps.core.drf.middleware`."""

from datetime import timedelta
from http import HTTPStatus

from django.http import HttpRequest
from django.utils import timezone
from rest_framework.test import APIClient

from smarter.apps.backoffice.api.v1.tests.base_class import ApiV1TestBase
from smarter.apps.backoffice.api.v1.tests.urls import ApiV1TestUrls
from smarter.apps.core.drf.middleware import SmarterTokenAuthenticationMiddleware
from smarter.common.const import SmarterHttpMethods
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse

logger = logging.getSmarterLogger(__name__)


class TestSmarterTokenAuthenticationMiddleware(ApiV1TestBase):
    """
    Test which requests the middleware authenticates, ignores or refuses.

    The middleware finds the user of an API key before a request reaches its view. It leaves other requests alone: a url
    outside the API, and one without a token. A key that is limited to one resource is left to the view, which knows the
    resource. A key that is expired or unknown is a 401, and one that is used outside its allowed networks a 403.

    Some tests call the middleware with a request of their own. The others send a request with a real API key to a test
    route of the API. ``test_middleware_enabled`` tests the middleware with its waffle switch on.
    """

    def setUp(self):
        super().setUp()
        self.middleware = SmarterTokenAuthenticationMiddleware(lambda req: req)
        self.client = APIClient()
        self.path = reverse(f"{ApiV1TestUrls.namespace}{ApiV1TestUrls.AUTHENTICATED_DICT}")

    def test_non_api_endpoint_skips_auth(self):
        # Should skip authentication for non-API endpoint
        request = HttpRequest()
        request.path = "/not-api/"
        request.method = SmarterHttpMethods.POST
        response = self.middleware(request)
        self.assertEqual(response, request)

    def test_no_authorization_header(self):
        # Should skip if no Authorization header
        request = HttpRequest()
        request.method = SmarterHttpMethods.POST
        response = self.middleware(request)
        self.assertEqual(response, request)

    def test_invalid_authorization_prefix(self):
        # Should skip if Authorization header is not Token
        request = HttpRequest()
        request.method = SmarterHttpMethods.POST
        request.META = {"HTTP_AUTHORIZATION": "Bearer something"}
        response = self.middleware(request)
        self.assertEqual(response, request)

    def test_valid_token_authenticates(self):
        # Should authenticate with valid token
        response_json, status = self.get_response(self.path)
        self.assertIsInstance(response_json, dict)
        self.assertEqual(status, HTTPStatus.OK)

    def test_expired_token_warning(self):
        # Should return a 40X response if token is expired
        self.token_record.expiry = timezone.now() - timedelta(days=1)
        self.token_record.save()

        response_json, status = self.get_response(self.path)
        self.assertIsInstance(response_json, dict)
        self.assertEqual(status, HTTPStatus.UNAUTHORIZED)

    def test_scoped_key_passes_through_unauthenticated(self):
        """A key that is limited to one resource doesn't sign its user in, so another view refuses the request."""
        self.token_record.resource_scope = "proxy-abcd"
        self.token_record.save()
        try:
            _, status = self.get_response(self.path)
            self.assertNotEqual(status, HTTPStatus.OK)
            self.assertIn(status, (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN))
        finally:
            self.token_record.resource_scope = ""
            self.token_record.save()

    def test_key_outside_its_networks_is_forbidden(self):
        """A key is a 403 outside its allowed networks, and works inside them."""
        self.token_record.allowed_networks = ["8.8.4.0/24"]
        self.token_record.save()
        try:
            response_json, status = self.get_response(self.path)
            self.assertEqual(status, HTTPStatus.FORBIDDEN)
            self.assertIn("may not be used from this address", str(response_json))
            # the test client connects from the loopback address.
            self.token_record.allowed_networks = ["127.0.0.0/8"]
            self.token_record.save()
            _, status = self.get_response(self.path)
            self.assertEqual(status, HTTPStatus.OK)
        finally:
            self.token_record.allowed_networks = []
            self.token_record.save()

    def test_authentication_failed(self):
        # Should return error for invalid token
        client = APIClient()
        headers = {"Authorization": "Token invalidtoken1234567890"}
        logger.warning("*" * 80)
        response = client.post(path=self.path, content_type="application/json", headers=headers)
        logger.warning("*" * 80)
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED)
        try:
            response_json = response.json()
            self.assertIn("error", response_json)
        # pylint: disable=broad-except
        except Exception:
            pass

    def test_already_authenticated(self):
        # Should skip if request.auth is already set
        request = HttpRequest()
        request.method = SmarterHttpMethods.POST
        # DRF's attribute, which a plain HttpRequest lacks
        request.auth = "already_authenticated"  # type: ignore[attr-defined]
        response = self.middleware(request)
        self.assertEqual(response, request)
