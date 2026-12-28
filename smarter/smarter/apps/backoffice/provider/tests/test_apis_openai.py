"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.apis.openai`, OpenAI's v1/chat/completions."""

from unittest.mock import patch

import httpx
import openai

from smarter.apps.backoffice.provider.services.text_completion.apis.openai import (
    OpenAIChatCompletionsApi,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.apps.backoffice.provider.services.text_completion.apis.openai"
REQUEST = httpx.Request("POST", "https://api.example.com/v1/chat/completions")


def bad_request(body: SmarterDictType) -> openai.BadRequestError:
    """A 400 from the provider, as the openai client raises it."""
    return openai.BadRequestError(
        "the openai client's message", response=httpx.Response(400, request=REQUEST), body=body
    )


class TestOpenAIChatCompletionsApi(SmarterTestBase):
    """Smarter's requests are sent as they are, and the openai client's errors are described for the harness."""

    def setUp(self):
        super().setUp()
        self.api = OpenAIChatCompletionsApi("https://api.example.com/v1/", "sk-test")
        self.request: SmarterDictType = {
            _InternalKeys.MODEL_KEY: "gpt-4o",
            _InternalKeys.MESSAGES_KEY: [user_message("Hello.")],
        }

    def test_auth_headers(self):
        """A request without the SDK authenticates with the api key as a bearer token, or with nothing."""
        self.assertEqual(self.api.auth_headers(), {"Authorization": "Bearer sk-test"})
        keyless = OpenAIChatCompletionsApi("https://api.example.com/v1/", None)
        self.assertEqual(keyless.auth_headers(), {})

    def test_request_url(self):
        """The url is the one that the SDK's client posts a completion to, with or without the base url's last slash."""
        url = "https://api.example.com/v1/chat/completions"
        self.assertEqual(self.api.request_url, url)
        self.assertEqual(OpenAIChatCompletionsApi("https://api.example.com/v1", "sk-test").request_url, url)
        self.assertIsNone(OpenAIChatCompletionsApi(None, "sk-test").request_url)
        sent_urls = []

        def answer(request: httpx.Request) -> httpx.Response:
            sent_urls.append(str(request.url))
            return httpx.Response(400, json={"error": {"message": "no"}})

        http_client = httpx.Client(transport=httpx.MockTransport(answer))
        api = OpenAIChatCompletionsApi("https://api.example.com/v1/", "sk-test", max_retries=0)
        with patch(f"{MODULE}.provider_http_client", return_value=http_client):
            with self.assertRaises(openai.BadRequestError):
                api.complete(self.request)
        self.assertEqual(sent_urls, [url])

    def test_complete_points_the_client_at_the_provider(self):
        with (
            patch(f"{MODULE}.configure_openai_module") as configure,
            patch(f"{MODULE}.openai.chat.completions.create", return_value="the answer") as create,
        ):
            response = self.api.complete(self.request)
        self.assertEqual(response, "the answer")
        configure.assert_called_once_with("https://api.example.com/v1/", "sk-test")
        create.assert_called_once_with(**self.request)

    def test_client_options(self):
        """A timeout or retries of the caller's own are its client's, and the request goes through that client."""
        self.assertEqual(self.api.client_options(), {})
        api = OpenAIChatCompletionsApi("https://api.example.com/v1/", "sk-test", timeout=15.0, max_retries=1)
        self.assertEqual(api.client_options(), {"timeout": 15.0, "max_retries": 1})
        client = api.client()
        self.assertIs(api.client(), client)
        self.assertEqual((client.timeout, client.max_retries), (15.0, 1))
        self.assertEqual(str(client.base_url), "https://api.example.com/v1/")
        with (
            patch(f"{MODULE}.configure_openai_module") as configure,
            patch.object(client.chat.completions, "create", return_value="the answer") as create,
        ):
            response = api.complete(self.request)
        self.assertEqual(response, "the answer")
        configure.assert_not_called()
        create.assert_called_once_with(**self.request)

    def test_the_request_body_is_the_request(self):
        body = self.api.request_body(self.request)
        self.assertEqual(body, self.request)
        self.assertIsNot(body, self.request)

    def test_a_rejected_parameter(self):
        error = bad_request({"message": "Unsupported value: 'temperature'.", "param": "temperature"})
        rejection = self.api.rejection_of(error)
        assert rejection is not None
        self.assertEqual(rejection.status_code, 400)
        self.assertEqual(rejection.message, "Unsupported value: 'temperature'.")
        self.assertEqual(rejection.parameter, "temperature")
        self.assertTrue(rejection.is_bad_request)
        self.assertFalse(rejection.rejects_tools_at_reasoning_effort)

    def test_a_request_longer_than_the_context_window(self):
        message = (
            "This model's maximum context length is 128000 tokens. However, your messages resulted in 130512 tokens."
        )
        error = bad_request({"message": message, "code": "context_length_exceeded"})
        rejection = self.api.rejection_of(error)
        assert rejection is not None
        self.assertTrue(rejection.exceeds_context_window)
        self.assertEqual(rejection.context_window, 128_000)

    def test_another_rejection_isnt_for_length(self):
        rejection = self.api.rejection_of(bad_request({"message": "Unsupported value: 'temperature'."}))
        assert rejection is not None
        self.assertFalse(rejection.exceeds_context_window)
        self.assertIsNone(rejection.context_window)

    def test_an_error_without_a_response(self):
        rejection = self.api.rejection_of(openai.APITimeoutError(request=REQUEST))
        assert rejection is not None
        self.assertEqual(rejection.status_code, 504)
        self.assertFalse(rejection.is_client_error)
        self.assertIsNone(rejection.parameter)

    def test_any_other_error_is_not_the_providers(self):
        self.assertIsNone(self.api.rejection_of(SmarterValueError("Smarter's own")))
        self.assertIsNone(self.api.rejection_of(KeyError("model")))
