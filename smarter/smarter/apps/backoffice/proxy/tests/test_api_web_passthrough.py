"""Test the Prompt Passthrough page's session api, :mod:`smarter.apps.backoffice.proxy.api.web.passthrough`."""

import re
from http import HTTPStatus
from typing import Optional
from unittest.mock import patch
from urllib.parse import urlparse

import httpx
from django.conf import settings
from django.test import Client, RequestFactory
from django.urls import reverse
from openai.types.chat import ChatCompletionMessageParam
from pydantic import JsonValue

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
)
from smarter.apps.backoffice.proxy.api.web.passthrough import (
    FORWARDED_HEADERS,
    forwarded_headers,
)
from smarter.apps.backoffice.proxy.api.web.urls import ProxyApiWebReverseNames as Names
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.services import Usage, configure_transport
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.lib import json, logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, user_message
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.console_source import console_source

from .base_classes import API_KEY, BASE_URL, ProxyTestBase

CHAT = {"model": "gpt-6-luna", "messages": [user_message("Hi")]}
PROXY_NAME = "test_web_passthrough_proxy"
CSRF_MODULE = "smarter.apps.core.account.middleware.csrf"

logger = logging.getSmarterLogger(__name__)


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
        self.record_charges.assert_called_once_with(
            self.test_proxy, self.staff_user_profile, Usage(12, 3, 15), None, journal_key=None
        )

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


# The Prompt Passthrough page's templates, in the web console's repository, smarter-sh/smarter-console, at the
# installed release.
PROMPT_TEMPLATES_PATH = "packages/smarter-prompt-passthrough/src/components/Prompt/templates.json"

DEFAULT_MAX_TOKENS = 1024
"""The page's max_tokens of an Anthropic message whose template has none."""

OPENAI_HOST = "api.openai.com"
GEMINI_HOST = "generativelanguage.googleapis.com"
GEMINI_MODELS = re.compile(r"^(v1beta|v1)/models/\*$")

REQUEST_ERRORS = (HTTPStatus.BAD_REQUEST, HTTPStatus.UNPROCESSABLE_ENTITY)
"""The provider's answers to a request that it can't accept as it is written: these fail the test.

Every other failure, e.g. a rate limit, a retired model or an outage, is the provider's, and is logged.
"""

ACCOUNT_ERROR_MARKERS = ("api key", "api_key", "credit", "billing", "quota")
"""Words of the provider's messages about the platform's account, not the request, which some send with a 400.

E.g. Google's "API key not valid", and Anthropic's "Your credit balance is too low".
"""

GEMINI_UNSUPPORTED_SCHEMA_KEYS = ("additionalProperties",)
"""The JSON Schema keywords that Gemini's function declarations reject, which the page drops."""


def family_of_path(path: str) -> Optional[str]:
    """
    The api family of a path, as the page's ``familyOfPath()`` decides it.

    :param path: A path of a Proxy, e.g. ``v1/messages``.
    :returns: ``openai``, ``anthropic``, ``cohere`` or ``gemini``, or None.
    """
    trimmed = path.strip().strip("/")
    if re.search(r"(^|/)chat/completions$", trimmed):
        return "openai"
    if re.search(r"(^|/)v1/messages$", trimmed):
        return "anthropic"
    if re.search(r"(^|/)v2/chat$", trimmed):
        return "cohere"
    if trimmed.endswith(":generateContent"):
        return "gemini"
    return None


def family_paths(proxy: SmarterDictType) -> list[str]:
    """
    The paths of a family that the page offers for a Proxy, as its ``requestPaths()`` does.

    :param proxy: The Proxy, as the list api returns it.
    :returns: The paths.
    """
    paths = []
    upstream_host = urlparse(proxy["upstreamUrl"]).hostname
    for allowed_path in proxy["allowedPaths"]:
        path = allowed_path
        if "*" in path:
            is_gemini = bool(GEMINI_MODELS.match(path)) and upstream_host == GEMINI_HOST
            if not is_gemini or not proxy["providerDefaultModel"]:
                continue
            path = path.replace("*", f"{proxy['providerDefaultModel']}:generateContent")
        if family_of_path(path) and path not in paths:
            paths.append(path)
    return paths


def is_account_error(content: str) -> bool:
    """Whether a provider's error message is about the platform's account, e.g. its key or credit, not the request."""
    lowered = content.lower()
    for marker in ACCOUNT_ERROR_MARKERS:
        if marker in lowered:
            return True
    return False


def gemini_schema(schema: JsonValue) -> JsonValue:
    """A tool's JSON Schema, without the keywords that Gemini rejects, as the page's ``geminiSchema()`` writes it."""
    if isinstance(schema, list):
        return [gemini_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    copy = {}
    for key, value in schema.items():
        if key in GEMINI_UNSUPPORTED_SCHEMA_KEYS:
            continue
        copy[key] = gemini_schema(value)
    return copy


def split_messages(body: SmarterDictType) -> tuple[str, list[ChatCompletionMessageParam]]:
    """The template's system prompt, and its conversation, starting with the user, as Anthropic and Gemini want it."""
    system_texts = []
    conversation: list[ChatCompletionMessageParam] = []
    for message in body.get("messages", []):
        if role_of(message) == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
            system_texts.append(content_text(content_of(message)))
            continue
        if not conversation and role_of(message) != OpenAIMessageKeys.USER_MESSAGE_KEY:
            continue
        conversation.append(message)
    return "\n\n".join(system_texts), conversation


EMPTY_SCHEMA = {"type": "object", "properties": {}}
"""The parameters of a template's tool that has none."""


def anthropic_request(body: SmarterDictType, model: str) -> SmarterDictType:
    """A template's Anthropic message, as the page's ``anthropicRequest()`` writes it."""
    system, conversation = split_messages(body)
    request: SmarterDictType = {"model": model, "max_tokens": body.get("max_tokens", DEFAULT_MAX_TOKENS)}
    if system:
        request["system"] = system
    messages = []
    for message in conversation:
        messages.append({"role": role_of(message), "content": content_text(content_of(message))})
    request["messages"] = messages
    tools = []
    for tool in body.get("tools") or []:
        function = tool["function"]
        parameters = function.get("parameters", EMPTY_SCHEMA)
        tools.append(
            {"name": function["name"], "description": function.get("description", ""), "input_schema": parameters}
        )
    if tools:
        request["tools"] = tools
    return request


def gemini_request(body: SmarterDictType) -> SmarterDictType:
    """A template's Gemini generateContent request, as the page's ``geminiRequest()`` writes it."""
    system, conversation = split_messages(body)
    request: SmarterDictType = {}
    if system:
        request["systemInstruction"] = {"parts": [{"text": system}]}
    contents = []
    for message in conversation:
        role = "model" if role_of(message) == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY else "user"
        contents.append({"role": role, "parts": [{"text": content_text(content_of(message))}]})
    request["contents"] = contents
    declarations = []
    for tool in body.get("tools") or []:
        function = tool["function"]
        parameters = gemini_schema(function.get("parameters", EMPTY_SCHEMA))
        declarations.append(
            {"name": function["name"], "description": function.get("description", ""), "parameters": parameters}
        )
    if declarations:
        request["tools"] = [{"functionDeclarations": declarations}]
    if body.get("max_tokens"):
        request["generationConfig"] = {"maxOutputTokens": body["max_tokens"]}
    return request


def openai_request(body: SmarterDictType, proxy: SmarterDictType) -> SmarterDictType:
    """A template's OpenAI chat completion, as the page's ``openaiRequest()`` writes it for a Proxy."""
    request = {"model": proxy["providerDefaultModel"], **body}
    is_openai = urlparse(proxy["upstreamUrl"]).hostname == OPENAI_HOST
    if is_openai and "max_tokens" in request:
        request["max_completion_tokens"] = request.pop("max_tokens")
    reasoning_effort = proxy.get("providerDefaultModelToolsReasoningEffort")
    if body.get("tools") and reasoning_effort:
        request["reasoning_effort"] = reasoning_effort
    return request


def native_request(family: str, body: SmarterDictType, proxy: SmarterDictType) -> SmarterDictType:
    """
    A template's request, as the page's ``nativeRequest()`` writes it for a Proxy.

    :param family: The path's api family.
    :param body: The template's body, an OpenAI chat completion without its model.
    :param proxy: The Proxy, as the list api returns it.
    :returns: The request body.
    """
    if family == "anthropic":
        return anthropic_request(body, proxy["providerDefaultModel"])
    if family == "gemini":
        return gemini_request(body)
    if family == "cohere":
        cohere = {"model": proxy["providerDefaultModel"], **body}
        return cohere
    return openai_request(body, proxy)


class TestPromptPassthroughTemplatesLive(TestAccountMixin):
    """
    Send every template of the Prompt Passthrough page through every built-in Proxy, to the real provider.

    Each request is written as the page writes it, for each path of a family that the page offers for the Proxy,
    from the Proxy as the list api serializes it, and sent through the session passthrough. The test fails when a
    provider refuses a request as it is written (:data:`REQUEST_ERRORS`), e.g. OpenAI's reasoning models'
    "Unsupported parameter: 'max_tokens'". These are live, billable requests.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # the unit tests never call a provider unless a test asks for it: this one does.
        configure_transport(httpx.HTTPTransport)
        cls.addClassCleanup(configure_transport, None)
        # charges and journal entries of the test account, which is deleted, are not what this test checks.
        for target in ("record_charges", "journal_proxy_request"):
            patcher = patch(f"smarter.apps.backoffice.proxy.services.forwarder.{target}")
            patcher.start()
            cls.addClassCleanup(patcher.stop)

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)

    def built_in_proxies(self) -> list[SmarterDictType]:
        """The active Proxies that the list api gives the page: the built-in ones, which every account may use."""
        listview_url = reverse(f"{Names.namespace}:{Names.listview_all}")
        response = self.client.post(f"{listview_url}?page_size=100")
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        proxies = []
        for proxy in json.loads(response.content)["objects"]:
            if proxy["isActive"] and proxy["providerDefaultModel"]:
                proxies.append(proxy)
        return proxies

    def test_every_template_through_every_proxy(self):
        """Test that each provider accepts each template's request, as the page writes it."""
        templates = json.loads(console_source(PROMPT_TEMPLATES_PATH))
        self.assertTrue(templates, f"no templates in {PROMPT_TEMPLATES_PATH}")
        proxies = self.built_in_proxies()
        if not proxies:
            self.skipTest("There are no built-in Proxies with a default model.")
        for proxy in proxies:
            for path in family_paths(proxy):
                family = str(family_of_path(path))
                for template in templates:
                    label = f"{proxy['name']} {path} / {template['name']}"
                    with self.subTest(proxy=proxy["name"], path=path, template=template["name"]):
                        request = native_request(family, template["body"], proxy)
                        response = self.client.post(
                            passthrough_url(proxy["name"], path),
                            data=json.dumps(request),
                            content_type="application/json",
                        )
                        status = response.status_code
                        if status == HTTPStatus.OK:
                            continue
                        content = response.content.decode("utf-8", errors="replace")[:500]
                        if status in REQUEST_ERRORS and not is_account_error(content):
                            self.fail(f"{label}: {status} {content}")
                        logger.warning("%s: the provider failed the request: %s %s", label, status, content)
