"""Test the Prompt Passthrough page's session api, :mod:`smarter.apps.proxy.api.web.passthrough`."""

from http import HTTPStatus
from unittest.mock import patch

from django.conf import settings
from django.test import Client, RequestFactory
from django.urls import reverse

from smarter.apps.proxy.api.web.passthrough import FORWARDED_HEADERS, forwarded_headers
from smarter.apps.proxy.api.web.urls import ProxyApiWebReverseNames as Names
from smarter.apps.proxy.models import Proxy
from smarter.apps.proxy.services import Usage
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.lib import json

from .base_classes import API_KEY, BASE_URL, ProxyTestBase

CHAT = {"model": "gpt-6-luna", "messages": [{"role": "user", "content": "Hi"}]}
PROXY_NAME = "test_web_passthrough_proxy"
CSRF_MODULE = "smarter.lib.django.middleware.csrf"


def passthrough_url(name: str, path: str = "") -> str:
    """The session passthrough url of a Proxy, and a path."""
    if path:
        return reverse(f"{Names.namespace}:{Names.passthrough}", kwargs={"name": name, "path": path})
    return reverse(f"{Names.namespace}:{Names.passthrough_root}", kwargs={"name": name})


class TestForwardedHeaders(ProxyTestBase):
    """Test that only the allowed browser headers are forwarded."""

    def test_only_content_type_and_accept(self):
        request = RequestFactory().post(
            "/",
            data="{}",
            content_type="application/json",
            HTTP_ACCEPT="application/json",
            HTTP_COOKIE="sessionid=secret-session",
            HTTP_X_CSRFTOKEN="csrf-token",
            HTTP_REFERER="https://example.com/",
            HTTP_AUTHORIZATION="Bearer browser-token",
        )
        headers = forwarded_headers(request)
        self.assertEqual(headers, {"content-type": "application/json", "accept": "application/json"})
        self.assertEqual(set(headers), set(FORWARDED_HEADERS))

    def test_no_headers(self):
        request = RequestFactory().get("/")
        self.assertEqual(forwarded_headers(request), {})


class TestProxyWebPassthroughApi(ProxyTestBase):
    """Test the session api's passthrough, as the Prompt Passthrough page calls it."""

    test_proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy(PROXY_NAME)

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.staff_user)
        self.addCleanup(self.client.logout)

    def post(self, path: str = "chat/completions", name: str = PROXY_NAME, **headers):
        return self.client.post(
            passthrough_url(name, path), data=json.dumps(CHAT), content_type="application/json", **headers
        )

    def test_urls(self):
        self.assertEqual(passthrough_url("openai"), "/api/web/proxy/passthrough/openai/")
        self.assertEqual(
            passthrough_url("openai", "chat/completions"), "/api/web/proxy/passthrough/openai/chat/completions"
        )

    def test_chat_completion(self):
        """Test that the request is forwarded with the provider's key, and charged to the session's user profile."""
        response = self.post()
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.assertEqual(json.loads(response.content)["usage"]["total_tokens"], 15)
        request = self.fake.last_request
        self.assertEqual(str(request.url), BASE_URL + "chat/completions")
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.headers["authorization"], f"Bearer {API_KEY}")
        self.assertEqual(json.loads(request.content), CHAT)
        self.record_charges.assert_called_once_with(self.test_proxy, self.staff_user_profile, Usage(12, 3, 15), None)

    def test_browser_headers_are_not_forwarded(self):
        """Test that the browser's cookies, CSRF token and other headers never reach the provider."""
        self.post(HTTP_REFERER="https://console.example.com/", HTTP_X_CSRFTOKEN="csrf-token")
        headers = self.fake.last_request.headers
        self.assertNotIn("cookie", headers)
        self.assertNotIn("x-csrftoken", headers)
        self.assertNotIn("referer", headers)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, str(headers))

    def test_get_with_a_query_string(self):
        response = self.client.get(passthrough_url(PROXY_NAME, "models") + "?limit=1")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        request = self.fake.last_request
        self.assertEqual(request.method, "GET")
        self.assertEqual(str(request.url), BASE_URL + "models?limit=1")

    def test_a_path_that_is_not_allowed(self):
        """Test that a Proxy's error is JSON, with its status, and that nothing is forwarded."""
        response = self.post(path="files")
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN, response.content)
        self.assertEqual(json.loads(response.content)["error"]["type"], "smarter_proxy_error")
        self.assertEqual(self.fake.requests, [])

    def test_an_unknown_proxy(self):
        response = self.post(name="no_such_proxy")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content)
        self.assertEqual(json.loads(response.content)["error"]["type"], "smarter_proxy_error")
        self.assertEqual(self.fake.requests, [])

    def test_requires_a_session(self):
        """Test that the passthrough doesn't answer without a session, and that an API key is not a session."""
        self.client.logout()
        for response in (
            self.post(),
            self.post(HTTP_AUTHORIZATION=f"Bearer {self.api_key()}"),
        ):
            with self.subTest(status=response.status_code):
                self.assertNotEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(self.fake.requests, [])

    def test_requires_the_csrf_token(self):
        """
        On a deployed platform, a POST without the session's CSRF token, e.g. from another web site, is refused.

        The local environment skips the check (see SmarterCsrfViewMiddleware.process_view), so the test runs the
        middleware with a copy of the settings whose environment is prod.
        """
        deployed = smarter_settings.model_copy(update={"environment": SmarterEnvironments.PROD})
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.staff_user)
        self.addCleanup(client.logout)
        url = passthrough_url(PROXY_NAME, "chat/completions")
        body = json.dumps(CHAT)
        with patch(f"{CSRF_MODULE}.smarter_settings", deployed):
            refused = client.post(url, data=body, content_type="application/json")
            self.assertEqual(self.fake.requests, [])
            token = "a" * 32
            client.cookies[settings.CSRF_COOKIE_NAME] = token
            accepted = client.post(url, data=body, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(refused.status_code, HTTPStatus.FORBIDDEN)
        self.assertEqual(accepted.status_code, HTTPStatus.OK, accepted.content)
        self.assertEqual(len(self.fake.requests), 1)
