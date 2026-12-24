"""Test the Proxy passthrough's api, :mod:`smarter.apps.backoffice.proxy.api.v1.views`, end to end."""

from http import HTTPStatus

import httpx
from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.proxy.api.v1.urls import ProxyApiV1ReverseViews as Names
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.services import PROXY_RESPONSE_HEADER, Usage
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.lib import json
from smarter.lib.openai.messages import user_message

from .base_classes import (
    API_KEY,
    BASE_URL,
    ProxyTestBase,
    get_test_text,
    read_stream,
    sse_response,
)

CHAT = {"model": "gpt-6-luna", "messages": [user_message("Hi")]}


def url(name: str, path: str = "") -> str:
    """The passthrough URL of a Proxy, and a path."""
    if path:
        return reverse(f"{Names.namespace}:{Names.passthrough}", kwargs={"name": name, "path": path})
    return reverse(f"{Names.namespace}:{Names.passthrough_root}", kwargs={"name": name})


class TestProxyPassthroughApi(ProxyTestBase):
    """Test the passthrough, as a provider's SDK calls it."""

    test_proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_api_proxy")

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.key = self.api_key()

    def post(self, path: str = "chat/completions", name: str = "test_api_proxy", data=None, **headers):
        return self.client.post(
            url(name, path), data=json.dumps(data or CHAT), content_type="application/json", **headers
        )

    def assert_charged(self, usage: Usage):
        """The request was charged to the Proxy, the caller, and the Smarter API key that sent it."""
        self.record_charges.assert_called_once()
        proxy, user_profile, charged_usage, api_key = self.record_charges.call_args.args
        self.assertEqual((proxy, user_profile, charged_usage), (self.test_proxy, self.staff_user_profile, usage))
        self.assertTrue(api_key.validate_token(self.key))

    def test_openai_sdk(self):
        """Test a chat completion, with the Smarter API key as an OpenAI SDK sends it."""
        response = self.post(HTTP_AUTHORIZATION=f"Bearer {self.key}")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.assertEqual(json.loads(response.content)["usage"]["total_tokens"], 15)
        self.assertEqual(response[PROXY_RESPONSE_HEADER], "test_api_proxy")
        request = self.fake.last_request
        self.assertEqual(str(request.url), BASE_URL + "chat/completions")
        self.assertEqual(request.headers["authorization"], f"Bearer {API_KEY}")
        self.assertNotIn(self.key, str(request.headers))
        self.assertEqual(json.loads(request.content), CHAT)
        self.assert_charged(Usage(12, 3, 15))

    def test_other_sdks(self):
        """Test the Smarter API key as the Anthropic, Gemini and Azure OpenAI SDKs send it, and as Smarter's CLI does."""
        for headers in (
            {"HTTP_X_API_KEY": self.key},
            {"HTTP_X_GOOG_API_KEY": self.key},
            {"HTTP_API_KEY": self.key},
            {"HTTP_AUTHORIZATION": f"Token {self.key}"},
        ):
            with self.subTest(headers=list(headers)):
                response = self.post(**headers)
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
                self.assertNotIn(self.key, str(self.fake.last_request.headers))

    def test_query_string_and_methods(self):
        response = self.client.get(url("test_api_proxy", "models/gpt-6-luna") + "?limit=1", HTTP_X_API_KEY=self.key)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.assertEqual(self.fake.last_request.method, "GET")
        self.assertEqual(str(self.fake.last_request.url), BASE_URL + "models/gpt-6-luna?limit=1")
        response = self.client.delete(url("test_api_proxy", "models/ft-x"), HTTP_X_API_KEY=self.key)
        self.assertEqual((response.status_code, self.fake.last_request.method), (HTTPStatus.OK, "DELETE"))

    def test_stream(self):
        stream = get_test_text("anthropic-stream.txt")
        self.fake.queue(sse_response(stream))
        response = self.post(HTTP_X_API_KEY=self.key, data={**CHAT, "stream": True})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(read_stream(response), stream)
        self.assert_charged(Usage(25, 15, 40))

    def test_unauthenticated(self):
        response = self.post()
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED)
        self.assertIn("Bearer", response["WWW-Authenticate"])
        self.assertEqual(
            self.post(HTTP_AUTHORIZATION="Bearer not-a-smarter-key-0123456789").status_code, HTTPStatus.UNAUTHORIZED
        )
        self.assertEqual(self.post(HTTP_AUTHORIZATION="Basic dXNlcjpwYXNz").status_code, HTTPStatus.UNAUTHORIZED)
        self.assertEqual(self.fake.requests, [])

    def test_session_not_accepted(self):
        """Test that the web console's session does not authenticate, so that other sites cannot use it."""
        self.client.force_login(self.staff_user)
        self.assertEqual(self.post().status_code, HTTPStatus.UNAUTHORIZED)
        self.assertEqual(self.fake.requests, [])

    def test_errors(self):
        """Test Smarter's own errors, in the shape that SDKs report."""
        response = self.post(name="test_api_no_such_proxy", HTTP_X_API_KEY=self.key)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        error = json.loads(response.content)["error"]
        self.assertEqual((error["type"], error["code"]), ("smarter_proxy_error", "proxy_not_found"))
        response = self.post(path="files", HTTP_X_API_KEY=self.key)
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        self.assertEqual(json.loads(response.content)["error"]["code"], "path_not_allowed")
        response = self.client.get(url("test_api_proxy"), HTTP_X_API_KEY=self.key)
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        self.assertEqual(self.fake.requests, [])

    def test_provider_error_passthrough(self):
        self.fake.queue(httpx.Response(401, json={"error": {"message": "Incorrect API key"}}))
        response = self.post(HTTP_X_API_KEY=self.key)
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED)
        self.assertEqual(json.loads(response.content)["error"]["message"], "Incorrect API key")


class TestProxyScopedKeys(ProxyTestBase):
    """Test a Smarter API key scoped to one Proxy: it calls that Proxy, and nothing else."""

    test_proxy: Proxy
    other_proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_api_scoped_proxy")
        cls.other_proxy = cls.create_proxy("test_api_scoped_other")

    def post(self, name: str, **headers):
        return Client().post(
            url(name, "chat/completions"), data=json.dumps(CHAT), content_type="application/json", **headers
        )

    def test_scoped_key_calls_its_proxy(self):
        """A key scoped to the Proxy calls it, with either Authorization scheme."""
        key = self.api_key(resource_scope=self.test_proxy.record_locator)
        response = self.post("test_api_scoped_proxy", HTTP_AUTHORIZATION=f"Bearer {key}")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        response = self.post("test_api_scoped_proxy", HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)

    def test_scoped_key_is_refused_by_other_proxies(self):
        """A key scoped to one Proxy finds no other."""
        key = self.api_key(resource_scope=self.test_proxy.record_locator)
        response = self.post("test_api_scoped_other", HTTP_AUTHORIZATION=f"Bearer {key}")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content)

    def test_scoped_key_lists_its_proxy_only(self):
        """The list of Proxies, for a scoped key, has only its Proxy."""
        key = self.api_key(resource_scope=self.test_proxy.record_locator)
        response = Client().get(reverse(f"{Names.namespace}:{Names.list_view}"), HTTP_AUTHORIZATION=f"Bearer {key}")
        names = [proxy["name"] for proxy in json.loads(response.content)["proxies"]]
        self.assertEqual(names, ["test_api_scoped_proxy"])

    def test_scoped_key_is_refused_by_the_rest_of_the_api(self):
        """A key scoped to a Proxy doesn't authenticate the cli api."""
        key = self.api_key(resource_scope=self.test_proxy.record_locator)
        response = Client().post("/api/v1/cli/whoami/", HTTP_AUTHORIZATION=f"Token {key}")
        self.assertIn(response.status_code, (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN), response.content)


class TestProxyKeyAccount(ProxyTestBase):
    """
    Test that a request acts as its Smarter API key's account, for a user who belongs to two.

    The staff user's key is issued in the test account. They then join a second account, whose
    profile is their newest, which the passthrough once charged every request to.
    """

    test_proxy: Proxy
    second_account: Account
    second_owner_profile: UserProfile
    second_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_api_key_account_proxy")
        _, cls.second_account, second_owner_profile = mortal_user_factory()
        cls.second_owner_profile = second_owner_profile
        cls.second_profile = UserProfile.objects.create(user=cls.staff_user, account=cls.second_account)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.second_profile.delete()
            factory_account_teardown(cls.second_owner_profile.user, cls.second_account, cls.second_owner_profile)
        finally:
            super().tearDownClass()

    def post(self, key: str):
        return Client().post(
            url("test_api_key_account_proxy", "chat/completions"),
            data=json.dumps(CHAT),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {key}",
        )

    def test_the_newest_profile_is_the_second(self):
        """The premise: without a key, the user resolves to their profile in the second account."""
        newest = UserProfile.get_cached_object(invalidate=True, user=self.staff_user)
        self.assertEqual(newest, self.second_profile)

    def test_charged_to_the_keys_account(self):
        """A key of the first account is charged to the first account."""
        response = self.post(self.api_key())
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.record_charges.assert_called_once()
        _, user_profile, _, _ = self.record_charges.call_args.args
        self.assertEqual(user_profile, self.staff_user_profile)
        self.assertEqual(user_profile.account, self.account)

    def test_proxy_resolved_from_the_keys_account(self):
        """A key of the second account can't use the first account's Proxy, which isn't shared with it."""
        response = self.post(self.api_key(user_profile=self.second_profile))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content)
        self.record_charges.assert_not_called()


class TestProxyListApi(ProxyTestBase):
    """Test the list of the Proxies that a caller may use."""

    def test_list(self):
        self.proxy("test_api_list_proxy")
        key = self.api_key()
        response = Client().get(reverse(f"{Names.namespace}:{Names.list_view}"), HTTP_AUTHORIZATION=f"Bearer {key}")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        proxies = {proxy["name"]: proxy for proxy in json.loads(response.content)["proxies"]}
        proxy = proxies["test_api_list_proxy"]
        self.assertTrue(proxy["url"].endswith("/api/v1/proxy/test_api_list_proxy/"))
        self.assertEqual(proxy["upstreamUrl"], BASE_URL)
        self.assertEqual(proxy["provider"], self.provider.name)
        self.assertNotIn(API_KEY, response.content.decode())

    def test_unauthenticated(self):
        response = Client().get(reverse(f"{Names.namespace}:{Names.list_view}"))
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED)
