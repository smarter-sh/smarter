"""Test :mod:`smarter.apps.backoffice.proxy.middleware`, and a request on a Proxy's custom host, end to end."""

from http import HTTPStatus
from unittest.mock import patch

from django.http import HttpRequest, HttpResponse
from django.test import Client, RequestFactory

from smarter.apps.backoffice.proxy.middleware import (
    CUSTOM_HOST_URLCONF,
    PROXY_ID_ATTRIBUTE,
    SmarterProxyCustomHostMiddleware,
    proxy_id_of,
)
from smarter.apps.backoffice.proxy.services import PROXY_RESPONSE_HEADER
from smarter.apps.core.account.tests.factories import mortal_user_factory
from smarter.lib import json
from smarter.lib.openai.messages import user_message

from .base_classes import API_KEY, BASE_URL, ProxyTestBase

DOMAIN = "llm.middleware-test.example.org"
HOST = f"test-middleware.{DOMAIN}"
CHAT = {"model": "gpt-6-luna", "messages": [user_message("Hi")]}


def ok(request: HttpRequest) -> HttpResponse:
    """The next middleware's response, which these tests don't look at."""
    return HttpResponse()


class TestSmarterProxyCustomHostMiddleware(ProxyTestBase):
    """The middleware routes a Proxy's custom host to the passthrough, and leaves every other host alone."""

    def setUp(self):
        super().setUp()
        self.domain = self.custom_domain(DOMAIN)
        self.test_proxy = self.proxy("test_middleware", custom_domain=self.domain)
        self.middleware = SmarterProxyCustomHostMiddleware(ok)

    def request(self, host: str) -> HttpRequest:
        request = RequestFactory().get("/models", HTTP_HOST=host)
        self.middleware.process_request(request)
        return request

    def test_custom_host(self):
        request = self.request(HOST)
        self.assertEqual(proxy_id_of(request), self.test_proxy.pk)
        self.assertEqual(request.urlconf, CUSTOM_HOST_URLCONF)  # type: ignore[attr-defined]

    def test_other_hosts(self):
        for host in ("testserver", f"nope.{DOMAIN}", "example.net"):
            with self.subTest(host=host):
                request = self.request(host)
                self.assertIsNone(proxy_id_of(request))
                self.assertFalse(hasattr(request, "urlconf"))

    def test_disabled(self):
        """While the Proxy app is disabled, custom hosts are not routed."""
        with patch("smarter.apps.backoffice.proxy.middleware.smarter_settings") as settings:
            settings.app_proxy_enable = False
            request = self.request(HOST)
        self.assertFalse(hasattr(request, PROXY_ID_ATTRIBUTE))


class TestProxyCustomHostEndToEnd(ProxyTestBase):
    """A provider's SDK calls the Proxy at https://<name>.<domain>/<path>, through every middleware."""

    def setUp(self):
        super().setUp()
        self.domain = self.custom_domain(DOMAIN)
        self.test_proxy = self.proxy("test_middleware", custom_domain=self.domain)
        self.client = Client()
        self.key = self.api_key()

    def post(self, path: str = "/chat/completions", host: str = HOST, **headers):
        return self.client.post(path, data=json.dumps(CHAT), content_type="application/json", HTTP_HOST=host, **headers)

    def test_chat_completion(self):
        """The host's root is the provider's base URL."""
        response = self.post(HTTP_AUTHORIZATION=f"Bearer {self.key}")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.assertEqual(response[PROXY_RESPONSE_HEADER], "test_middleware")
        request = self.fake.last_request
        self.assertEqual(str(request.url), BASE_URL + "chat/completions")
        self.assertEqual(request.headers["authorization"], f"Bearer {API_KEY}")

    def test_unauthenticated(self):
        response = self.post()
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED, response.content)
        self.assertEqual(self.fake.requests, [])

    def test_not_shared_with_the_caller(self):
        """A caller who may not use the Proxy is told it doesn't exist.

        The Proxy is a staff user's: a superuser's, e.g. the test account's admin's, is every account's to use.
        """
        domain = self.custom_domain("llm.middleware-unshared.example.org", user_profile=self.staff_user_profile)
        self.proxy("test_middleware", user_profile=self.staff_user_profile, custom_domain=domain)
        other_user, other_account, other_user_profile = mortal_user_factory()
        self.addCleanup(other_account.delete)
        # staff, so that it may have an api key, but not a superuser, who may read every Proxy.
        other_user.is_staff = True
        other_user.save()
        host = "test-middleware.llm.middleware-unshared.example.org"
        response = self.post(host=host, HTTP_AUTHORIZATION=f"Bearer {self.api_key(other_user_profile)}")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content)
        self.assertEqual(json.loads(response.content)["error"]["code"], "proxy_not_found")
        self.assertEqual(self.fake.requests, [])

    def test_security_middleware_accepts_the_host(self):
        """With the security middleware's switch on, the custom host is accepted, though it isn't an allowed host."""
        with patch("smarter.apps.frontoffice.llmclient.middleware.security.waffle.switch_is_active", return_value=True):
            response = self.post(HTTP_AUTHORIZATION=f"Bearer {self.key}")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)

    def test_unknown_host_under_the_domain(self):
        """Django allows every host under a verified domain; the security middleware refuses those that no one answers."""
        with patch("smarter.apps.frontoffice.llmclient.middleware.security.waffle.switch_is_active", return_value=True):
            response = self.post(host=f"nope.{DOMAIN}", HTTP_AUTHORIZATION=f"Bearer {self.key}")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.fake.requests, [])
