"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.apis.anthropic`, Anthropic's v1/messages."""

from unittest.mock import patch

import anthropic
import httpx2
from anthropic._constants import ANTHROPIC_API_VERSION
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage
from openai.types.chat import ChatCompletionMessageFunctionToolCallParam

from smarter.apps.backoffice.provider.services.text_completion.apis import (
    anthropic as module,
)
from smarter.apps.backoffice.provider.services.text_completion.apis.anthropic import (
    AnthropicMessagesApi,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.openai.messages import (
    assistant_message,
    system_message,
    tool_message,
    user_message,
)
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")

WEATHER_TOOL: SmarterDictType = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "The weather in a city.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
    },
}

WEATHER_CALL: ChatCompletionMessageFunctionToolCallParam = {
    "id": "toolu_1",
    "type": "function",
    "function": {"name": "get_weather", "arguments": '{"city": "Paris"}'},
}


def answer(*blocks, stop_reason: str = "end_turn") -> Message:
    """An answer of the Messages api, as the SDK returns it."""
    usage = Usage(input_tokens=10, output_tokens=5, cache_read_input_tokens=3, cache_creation_input_tokens=None)
    return Message(
        id="msg_1",
        type="message",
        role="assistant",
        model="claude-haiku-5-5",
        content=list(blocks),
        stop_reason=stop_reason,  # type: ignore[arg-type]
        usage=usage,
    )


class TestMessagesRequest(SmarterTestBase):
    """A Chat Completions request becomes a Messages request."""

    def test_the_conversation(self):
        """System messages become the system prompt, and tool results join the user's turn that follows them."""
        caller = assistant_message("Let me look.")
        caller["tool_calls"] = [WEATHER_CALL]  # type: ignore[typeddict-unknown-key]
        request = module.messages_request(
            {
                "model": "claude-haiku-5-5",
                "messages": [
                    system_message("Be brief."),
                    user_message("Weather in Paris?"),
                    caller,
                    tool_message('{"forecast": "sunny"}', "toolu_1"),
                    user_message("Thanks."),
                ],
            }
        )
        self.assertEqual(request["system"], "Be brief.")
        self.assertEqual(request["max_tokens"], module.DEFAULT_MAX_TOKENS)
        turns = request["messages"]
        self.assertEqual([turn["role"] for turn in turns], ["user", "assistant", "user"])
        self.assertEqual(
            turns[1]["content"],
            [
                {"type": "text", "text": "Let me look."},
                {"type": "tool_use", "id": "toolu_1", "name": "get_weather", "input": {"city": "Paris"}},
            ],
        )
        self.assertEqual(
            turns[2]["content"],
            [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": '{"forecast": "sunny"}'},
                {"type": "text", "text": "Thanks."},
            ],
        )

    def test_the_settings(self):
        """The temperature isn't sent, the effort is, and a forced tool choice becomes auto."""
        request = module.messages_request(
            {
                "model": "claude-haiku-5-5",
                "messages": [user_message("Hi.")],
                "temperature": 1.5,
                "max_completion_tokens": 300,
                "reasoning_effort": "minimal",
                "tools": [WEATHER_TOOL],
                "tool_choice": "required",
            }
        )
        self.assertNotIn("temperature", request)
        self.assertEqual(request["max_tokens"], 300)
        self.assertEqual(request["output_config"], {"effort": "low"})
        self.assertEqual(
            request["tools"],
            [
                {
                    "name": "get_weather",
                    "description": "The weather in a city.",
                    "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}},
                }
            ],
        )
        self.assertEqual(request["tool_choice"], {"type": "auto"})

    def test_tool_choices(self):
        cases = [
            ("none", {"type": "none"}),
            ("auto", {"type": "auto"}),
            ({"type": "function", "function": {"name": "get_weather"}}, {"type": "auto"}),
        ]
        for tool_choice, expected in cases:
            with self.subTest(tool_choice=tool_choice):
                self.assertEqual(module.translated_tool_choice(tool_choice), expected)

    def test_a_tool_without_parameters_or_description(self):
        tool = module.translated_tool({"type": "function", "function": {"name": "now"}})
        self.assertEqual(tool, {"name": "now", "input_schema": {"type": "object", "properties": {}}})

    def test_images(self):
        """An image's data url becomes its base64 data, and any other url stays a url."""
        blocks = module.content_blocks(
            [
                {"type": "text", "text": "What is it?"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KG"}},
                {"type": "image_url", "image_url": {"url": "https://example.com/cat.png"}},
                {"type": "text", "text": ""},
            ]
        )
        self.assertEqual(
            blocks,
            [
                {"type": "text", "text": "What is it?"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KG"}},
                {"type": "image", "source": {"type": "url", "url": "https://example.com/cat.png"}},
            ],
        )
        self.assertEqual(module.content_blocks(None), [])

    def test_arguments_that_are_not_an_object(self):
        cases = ["not json", "[1, 2]"]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                call = {"id": "t", "function": {"name": "f", "arguments": arguments}}
                self.assertEqual(module.tool_use_block(call)["input"], {})

    def test_the_sdk_base_url(self):
        cases = [
            ("https://api.anthropic.com/v1/", "https://api.anthropic.com"),
            ("https://api.anthropic.com", "https://api.anthropic.com"),
            ("https://llm.example.com/anthropic/v1", "https://llm.example.com/anthropic"),
            (None, None),
        ]
        for base_url, expected in cases:
            with self.subTest(base_url=base_url):
                self.assertEqual(module.sdk_base_url(base_url), expected)


class TestChatCompletionOf(SmarterTestBase):
    """An answer of the Messages api becomes a ChatCompletion."""

    def test_text(self):
        completion = module.chat_completion_of(answer(TextBlock(type="text", text="Sunny.")))
        choice = completion.choices[0]
        self.assertEqual(choice.message.content, "Sunny.")
        self.assertIsNone(choice.message.tool_calls)
        self.assertEqual(choice.finish_reason, "stop")
        usage = completion.usage
        assert usage is not None
        self.assertEqual((usage.prompt_tokens, usage.completion_tokens, usage.total_tokens), (13, 5, 18))

    def test_tool_calls(self):
        block = ToolUseBlock(type="tool_use", id="toolu_1", name="get_weather", input={"city": "Paris"})
        completion = module.chat_completion_of(answer(block, stop_reason="tool_use"))
        choice = completion.choices[0]
        self.assertIsNone(choice.message.content)
        self.assertEqual(choice.finish_reason, "tool_calls")
        tool_call = (choice.message.tool_calls or [])[0]
        self.assertEqual(tool_call.id, "toolu_1")
        self.assertEqual(tool_call.function.name, "get_weather")  # type: ignore[union-attr]
        arguments = json.loads(tool_call.function.arguments)  # type: ignore[union-attr]
        self.assertEqual(arguments, {"city": "Paris"})

    def test_finish_reasons(self):
        cases = [
            ("max_tokens", "length"),
            ("model_context_window_exceeded", "length"),
            ("refusal", "content_filter"),
        ]
        for stop_reason, expected in cases:
            with self.subTest(stop_reason=stop_reason):
                completion = module.chat_completion_of(answer(stop_reason=stop_reason))
                self.assertEqual(completion.choices[0].finish_reason, expected)

    def test_an_unknown_finish_reason(self):
        """A stop reason that a newer api version adds, which this SDK doesn't know, finishes as stop."""
        # model_copy(update=...) changes a field without validating it, as the SDK reads a response that it doesn't know.
        message = answer().model_copy(update={"stop_reason": "something_new"})
        completion = module.chat_completion_of(message)
        self.assertEqual(completion.choices[0].finish_reason, "stop")


class TestAnthropicMessagesApi(SmarterTestBase):
    """The api sends the translated request through the egress transport, and describes the SDK's errors."""

    def setUp(self):
        super().setUp()
        self.api = AnthropicMessagesApi("https://api.anthropic.com/v1/", "sk-ant-test")
        self.request: SmarterDictType = {"model": "claude-haiku-5-5", "messages": [user_message("Hi.")]}

    def test_auth_headers(self):
        """A request without the SDK sends the headers that the SDK sends: the api key's, and the api's version."""
        headers = self.api.auth_headers()
        self.assertEqual(headers["anthropic-version"], ANTHROPIC_API_VERSION)
        for name, value in self.api.client().auth_headers.items():
            self.assertEqual(headers[name], value)
        keyless = AnthropicMessagesApi("https://api.anthropic.com/v1/", None)
        self.assertEqual(keyless.auth_headers(), {})

    def test_request_url(self):
        """The url is the one that the SDK's client posts a message to, whether or not the base url ends in /v1."""
        sent_urls = []

        def reject(request: httpx2.Request) -> httpx2.Response:
            sent_urls.append(str(request.url))
            return httpx2.Response(400, json={"error": {"message": "no"}})

        client = httpx2.Client(transport=httpx2.MockTransport(reject))
        for base_url in ("https://api.example.com", "https://api.example.com/v1/"):
            api = AnthropicMessagesApi(base_url, "sk-test", max_retries=0)
            self.assertEqual(api.request_url, "https://api.example.com/v1/messages")
            with patch.object(module, "http_client", return_value=client):
                with self.assertRaises(anthropic.BadRequestError):
                    api.complete({"model": "claude", "messages": [user_message("Hello.")]})
        self.assertEqual(sent_urls, ["https://api.example.com/v1/messages"] * 2)
        self.assertIsNone(AnthropicMessagesApi(None, "sk-test").request_url)

    def test_complete(self):
        reply = answer(TextBlock(type="text", text="Hello."))
        with patch("anthropic.resources.messages.Messages.create", return_value=reply) as create:
            completion = self.api.complete(self.request)
        self.assertEqual(completion.choices[0].message.content, "Hello.")
        create.assert_called_once_with(**module.messages_request(self.request))

    def test_the_client(self):
        """The client calls the Provider's host, through the egress transport, shared by every client."""
        client = self.api.client()
        self.assertEqual(str(client.base_url), "https://api.anthropic.com")
        self.assertIs(client._client, module.http_client())  # pylint: disable=protected-access
        self.assertIsInstance(
            module.http_client()._transport, module.Httpx2ProviderTransport
        )  # pylint: disable=protected-access

    def test_client_options(self):
        """A timeout or retries of the caller's own are its client's; without them, the client keeps the SDK's."""
        api = AnthropicMessagesApi("https://api.anthropic.com/v1/", "sk-ant-test", timeout=15.0, max_retries=1)
        client = api.client()
        self.assertEqual((client.timeout, client.max_retries), (15.0, 1))
        default = self.api.client()
        self.assertEqual(
            (default.timeout, default.max_retries), (anthropic.DEFAULT_TIMEOUT, anthropic.DEFAULT_MAX_RETRIES)
        )

    def test_json_mode(self):
        """In JSON mode, a JSON answer in a code fence is unwrapped, so that it parses; otherwise, it is kept."""
        fenced = '```json\n{"tone": "warm"}\n```'
        json_request: SmarterDictType = {**self.request, "response_format": {"type": "json_object"}}
        cases = [(json_request, '{"tone": "warm"}'), (self.request, fenced)]
        for request, content in cases:
            with self.subTest(response_format=request.get("response_format")):
                reply = answer(TextBlock(type="text", text=fenced))
                with patch("anthropic.resources.messages.Messages.create", return_value=reply) as create:
                    completion = self.api.complete(request)
                self.assertEqual(completion.choices[0].message.content, content)
                self.assertNotIn("response_format", create.call_args.kwargs)

    def test_unfenced(self):
        self.assertEqual(module.unfenced(' {"a": 1}\n'), '{"a": 1}')
        self.assertEqual(module.unfenced('```\n{"a": 1}\n```'), '{"a": 1}')
        self.assertEqual(module.unfenced("```json\n{}"), "```json\n{}")
        self.assertFalse(module.asks_for_json({"response_format": {"type": "text"}}))
        self.assertFalse(module.asks_for_json({"response_format": "json_object"}))

    def test_the_request_body(self):
        self.assertEqual(self.api.request_body(self.request), module.messages_request(self.request))

    def test_a_rejection(self):
        body = {"type": "error", "error": {"type": "invalid_request_error", "message": "max_tokens: too large"}}
        response = httpx2.Response(400, request=REQUEST)
        error = anthropic.BadRequestError("Error code: 400", response=response, body=body)
        rejection = self.api.rejection_of(error)
        assert rejection is not None
        self.assertEqual(rejection.status_code, 400)
        self.assertEqual(rejection.message, "max_tokens: too large")
        self.assertEqual(rejection.parameter, "max_tokens")

    def test_a_request_longer_than_the_context_window(self):
        message = "prompt is too long: 210000 tokens > 200000 maximum"
        body = {"type": "error", "error": {"type": "invalid_request_error", "message": message}}
        response = httpx2.Response(400, request=REQUEST)
        error = anthropic.BadRequestError("Error code: 400", response=response, body=body)
        rejection = self.api.rejection_of(error)
        assert rejection is not None
        self.assertTrue(rejection.exceeds_context_window)
        self.assertEqual(rejection.context_window, 200_000)

    def test_a_rejection_without_a_body(self):
        response = httpx2.Response(404, request=REQUEST)
        error = anthropic.NotFoundError("model not found", response=response, body=None)
        rejection = self.api.rejection_of(error)
        assert rejection is not None
        self.assertEqual(
            (rejection.status_code, rejection.message, rejection.parameter), (404, "model not found", None)
        )

    def test_errors_without_a_response(self):
        cases = [
            (anthropic.APITimeoutError(request=REQUEST), 504),
            (anthropic.APIConnectionError(request=REQUEST), 502),
            (anthropic.AnthropicError("broken"), 502),
        ]
        for error, status_code in cases:
            with self.subTest(error=type(error).__name__):
                rejection = self.api.rejection_of(error)
                assert rejection is not None
                self.assertEqual(rejection.status_code, status_code)

    def test_any_other_error_is_not_the_providers(self):
        self.assertIsNone(self.api.rejection_of(SmarterValueError("Smarter's own")))
