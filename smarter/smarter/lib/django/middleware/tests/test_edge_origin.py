"""Test :class:`smarter.lib.django.middleware.edge_origin.SmarterEdgeOriginMiddleware`."""

import asyncio
from http import HTTPStatus
from unittest.mock import MagicMock, patch

from django.http import HttpResponse
from django.test import RequestFactory
from pydantic import SecretStr

from smarter.lib.django.middleware.edge_origin import (
    EDGE_META_KEY,
    SmarterEdgeOriginMiddleware,
    edge_secrets,
)
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.narrowing import http_response

MODULE = "smarter.lib.django.middleware.edge_origin"
PLATFORM = "platform.example.com"
API = "api.platform.example.com"
CHATBOT = "chatbot.3141-5926-5359.api.platform.example.com"
CLIENT = "8.8.4.4"


def settings(secrets: str | None) -> MagicMock:
    """Smarter's settings, with the edge secrets and the environment's two domains."""
    mock = MagicMock(
        environment_platform_domain=PLATFORM,
        environment_api_domain=API,
        platform_edge_origin_secrets=SecretStr(secrets) if secrets is not None else None,
    )
    return mock


class TestSmarterEdgeOriginMiddleware(SmarterTestBase):
    """Test that a request for the platform or api host must come through the edge."""

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()
        self.seen: list = []

    def get_response(self, request):
        """Record what the rest of the chain saw."""
        self.seen.append(dict(request.META))
        return HttpResponse("ok")

    def request(self, host=PLATFORM, ip=CLIENT, secret=None):
        """A request for a host, from an address, with or without the edge header."""
        request = self.factory.get("/api/v1/mcp/", HTTP_HOST=host, REMOTE_ADDR=ip)
        if secret is not None:
            request.META[EDGE_META_KEY] = secret
        return request

    def call(self, request, secrets: str | None = "s3cret"):
        """Run the middleware on a request, with the given secrets."""
        middleware = SmarterEdgeOriginMiddleware(self.get_response)
        with patch(f"{MODULE}.smarter_settings", settings(secrets)):
            response = http_response(middleware(request))
        return response

    def test_off_by_default(self):
        """Without secrets, every request goes through."""
        self.assertEqual(self.call(self.request(), secrets=None).status_code, HTTPStatus.OK)
        self.assertEqual(self.call(self.request(), secrets=" , ").status_code, HTTPStatus.OK)

    def test_refuses_the_platform_and_api_hosts_without_the_secret(self):
        for host in (PLATFORM, API, f"{API}:443", API.upper()):
            self.assertEqual(self.call(self.request(host=host)).status_code, HTTPStatus.FORBIDDEN, host)
            self.assertEqual(self.call(self.request(host=host, secret="wrong")).status_code, HTTPStatus.FORBIDDEN, host)
        self.assertEqual(self.seen, [])

    def test_accepts_the_secret_and_removes_it(self):
        response = self.call(self.request(secret="s3cret"))
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertNotIn(EDGE_META_KEY, self.seen[0])

    def test_accepts_every_secret_of_a_rotation(self):
        for secret in ("new", "old"):
            response = self.call(self.request(secret=secret), secrets="new, old")
            self.assertEqual(response.status_code, HTTPStatus.OK, secret)

    def test_other_hosts_go_through(self):
        """A deployed chatbot's host reaches the load balancer directly, and the header is still removed."""
        response = self.call(self.request(host=CHATBOT, secret="anything"))
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertNotIn(EDGE_META_KEY, self.seen[0])

    def test_private_addresses_go_through(self):
        """Kubernetes' probes reach the pod directly, from inside the cluster."""
        response = self.call(self.request(ip="10.0.0.1"))
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_async(self):
        async def get_response(request):
            return HttpResponse("ok")

        middleware = SmarterEdgeOriginMiddleware(get_response)
        with patch(f"{MODULE}.smarter_settings", settings("s3cret")):
            refused = middleware(self.request())
            accepted = middleware(self.request(secret="s3cret"))
            assert asyncio.iscoroutine(refused)
            assert asyncio.iscoroutine(accepted)
            self.assertEqual(http_response(asyncio.run(refused)).status_code, HTTPStatus.FORBIDDEN)
            self.assertEqual(http_response(asyncio.run(accepted)).status_code, HTTPStatus.OK)

    def test_edge_secrets(self):
        with patch(f"{MODULE}.smarter_settings", settings(" a ,b,, ")):
            self.assertEqual(edge_secrets(), ["a", "b"])
