"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.utils`."""

from unittest import TestCase

from openai.types.chat import (
    ChatCompletionMessageFunctionToolCallParam,
)
from openai.types.chat.chat_completion_message_function_tool_call_param import Function

from smarter.apps.backoffice.provider.services.text_completion import utils
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    assistant_message,
    content_text,
    system_message,
    tool_message,
    user_message,
    user_message_of_parts,
)
from smarter.lib.unittest.narrowing import json_object

MESSAGES: list[SmarterThreadMessage] = [
    system_message("You are helpful."),
    user_message("first"),
    assistant_message("answer"),
    user_message("second"),
]


class TestHttpResponseFactory(TestCase):
    """Test the standardized http responses."""

    def test_ok_and_error(self):
        response = json_object(utils.http_response_factory(200, {"a": 1}))
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"]), {"a": 1})
        response = json_object(utils.http_response_factory(400, {"error": "bad"}, debug_mode=True))
        self.assertEqual(json.loads(response["body"]), {"error": "bad"})

    def test_invalid_status(self):
        for status in (99, 600):
            with self.subTest(status=status), self.assertRaises(SmarterValueError):
                utils.http_response_factory(status, {})

    def test_exception_response_factory(self):
        try:
            raise ValueError("test error")
        except ValueError as e:
            response = json_object(utils.exception_response_factory(e, request_meta_data={"x": 1}))
        self.assertEqual(response["error"], "test error")
        self.assertIn("ValueError", response["description"])


class TestRequestParsing(TestCase):
    """Test parsing and validating a request body."""

    def test_get_request_body(self):
        self.assertEqual(utils.get_request_body({"messages": MESSAGES})["messages"], MESSAGES)
        self.assertEqual(utils.get_request_body(json.dumps({"messages": MESSAGES}))["messages"], MESSAGES)

    def test_get_request_body_invalid(self):
        for data in ("not json", 42):
            with self.subTest(data=data), self.assertRaises(SmarterValueError):
                utils.get_request_body(data)

    def test_parse_request(self):
        messages, input_text = utils.parse_request({"messages": MESSAGES})
        self.assertEqual(messages, MESSAGES)
        self.assertEqual(input_text, "second")
        messages, _ = utils.parse_request({"messages": json.dumps(MESSAGES)})
        self.assertEqual(messages, MESSAGES)

    def test_parse_request_invalid(self):
        for request in (
            {},
            {"messages": "not json"},
            {"messages": "{}"},
            {"messages": ["not a dict"]},
            {"messages": [{OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.USER_MESSAGE_KEY}]},
        ):
            with self.subTest(request=request), self.assertRaises(SmarterValueError):
                utils.parse_request(request)


class TestMessageHelpers(TestCase):
    """Test the helpers that read messages."""

    def test_content_for_role(self):
        self.assertEqual(utils.get_content_for_role(MESSAGES, OpenAIMessageKeys.USER_MESSAGE_KEY), "second")
        self.assertEqual(utils.get_content_for_role(MESSAGES, OpenAIMessageKeys.TOOL_MESSAGE_KEY), "")


class TestCapMessageHistory(TestCase):
    """Test that the oldest turns of a long thread are left out of the request."""

    THREAD: list[SmarterThreadMessage] = [
        system_message("s" * 10),
        assistant_message("w" * 10),
        user_message("a" * 100),
        assistant_message(
            None,
            tool_calls=[
                ChatCompletionMessageFunctionToolCallParam(
                    id="call_1", type="function", function=Function(name="f", arguments="{}")
                )
            ],
        ),
        tool_message("t" * 100, tool_call_id="call_1"),
        assistant_message("b" * 100),
        user_message("c" * 100),
        assistant_message("d" * 100),
        user_message("e" * 100),
    ]

    def test_message_characters(self):
        self.assertEqual(utils.message_characters(user_message("abc")), 3)
        self.assertEqual(
            utils.message_characters(assistant_message(None)),
            0,
        )
        self.assertGreater(utils.message_characters(self.THREAD[3]), 0)
        self.assertGreater(utils.message_characters(user_message_of_parts(["a part"])), 0)

    def test_a_short_thread_is_unchanged(self):
        self.assertIs(utils.cap_message_history(self.THREAD, 10_000), self.THREAD)

    def test_the_oldest_whole_turns_are_left_out(self):
        """The first turn, with its tool call and reply, is left out; the system message stays."""
        capped = utils.cap_message_history(self.THREAD, 450)
        self.assertEqual([content_text(content_of(m))[0] for m in capped], ["s", "c", "d", "e"])
        self.assertEqual(len(self.THREAD), 9)

    def test_the_system_prompt_and_latest_turn_are_always_kept(self):
        capped = utils.cap_message_history(self.THREAD, 1)
        self.assertEqual(capped, [self.THREAD[0], self.THREAD[-1]])

    def test_a_single_turn_is_never_cut(self):
        thread: list[SmarterThreadMessage] = [system_message("s"), user_message("x" * 1000)]
        self.assertIs(utils.cap_message_history(thread, 10), thread)
