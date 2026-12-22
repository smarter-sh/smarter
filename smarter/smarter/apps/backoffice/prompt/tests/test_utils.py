"""Test configuration Settings class."""

import os

from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageFunctionToolCallParam,
)
from openai.types.chat.chat_completion_message_function_tool_call_param import Function

from smarter.apps.backoffice.prompt.tests.test_setup import get_test_file
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    note_message,
    pending_tool_calls,
    tool_calls_of,
    tool_rounds_since_user,
)
from smarter.apps.backoffice.provider.services.text_completion.utils import (
    exception_response_factory,
    get_content_for_role,
    get_request_body,
    http_response_factory,
    pair_tool_messages,
    parse_request,
)
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    assistant_message,
    system_message,
    tool_message,
    user_message,
)
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.narrowing import json_object

HERE = os.path.abspath(os.path.dirname(__file__))


class TestUtils(SmarterTestBase):
    """Test utils."""

    # Get the directory of the current script
    here = HERE
    request = get_test_file("json/passthrough_openai_v2_request.json")
    response = get_test_file("json/passthrough_openai_v2_response.json")

    def test_http_response_factory(self):
        """Test test_http_response_factory."""
        retval = json_object(http_response_factory(200, self.response))
        self.assertEqual(retval["statusCode"], 200)
        self.assertEqual(retval["body"], json.dumps(self.response))
        self.assertEqual(retval["isBase64Encoded"], False)
        self.assertEqual(retval["headers"]["Content-Type"], "application/json")

    def test_exception_response_factory(self):
        """Test exception_response_factory."""
        try:
            raise AssertionError("test")
        except AssertionError as exception:
            retval = exception_response_factory(exception)
            self.assertIn("error", retval)
            self.assertIn("description", retval)

    def test_get_request_body(self):
        """Test get_request_body."""
        request_body = get_request_body(self.request)
        self.assertEqual(request_body, self.request)
        self.assertIn("messages", request_body)

    def test_parse_request(self):
        """Test parse_request."""
        request_body = get_request_body(self.request)
        messages, input_text = parse_request(request_body)
        self.assertEqual(input_text, "return the integer value 42.")
        self.assertEqual(len(messages), 2)

    def test_get_content_for_role(self):
        """Test get_content_for_role."""
        request_body = get_request_body(self.request)
        messages, _ = parse_request(request_body)
        system_text = get_content_for_role(messages, OpenAIMessageKeys.SYSTEM_MESSAGE_KEY)
        user_text = get_content_for_role(messages, OpenAIMessageKeys.USER_MESSAGE_KEY)
        self.assertEqual(system_text, "you always return the integer value 42.")
        self.assertEqual(user_text, "return the integer value 42.")


def tool_call(call_id: str) -> ChatCompletionMessageFunctionToolCallParam:
    """Return an assistant tool call."""
    function = Function(name="example_tool", arguments="{}")
    call = ChatCompletionMessageFunctionToolCallParam(id=call_id, type="function", function=function)
    return call


def tool_calls_message(*call_ids: str) -> ChatCompletionAssistantMessageParam:
    """Return an assistant message that makes one tool call per id, and says nothing."""
    calls = [tool_call(call_id) for call_id in call_ids]
    message = assistant_message(None, tool_calls=calls)
    return message


class TestPairToolMessages(SmarterTestBase):
    """Test that pair_tool_messages() pairs every tool call with its tool reply, as OpenAI requires."""

    system = system_message("You are helpful.")
    user = user_message("Tell me about Smarter")
    reply = assistant_message("Smarter is a platform.")

    def test_paired_thread_is_unchanged(self):
        """Test that a thread whose tool calls are all answered is returned unchanged."""
        messages: list[SmarterThreadMessage] = [
            self.system,
            self.user,
            tool_calls_message("a", "b"),
            tool_message("A", tool_call_id="a"),
            tool_message("B", tool_call_id="b"),
            self.reply,
        ]
        self.assertEqual(pair_tool_messages(messages), messages)

    def test_orphan_tool_message_is_removed(self):
        """Test that a tool reply without its assistant tool call, as the chat window sends it, is removed."""
        messages: list[SmarterThreadMessage] = [self.system, self.user, tool_message("A", tool_call_id="a"), self.reply]
        self.assertEqual(pair_tool_messages(messages), [self.system, self.user, self.reply])

    def test_unanswered_tool_call_is_removed(self):
        """Test that a tool call without a reply is removed, and that the assistant message stays valid."""
        partly = tool_calls_message("a", "b")
        answer = tool_message("A", tool_call_id="a")
        retval = pair_tool_messages([self.user, partly, answer])
        self.assertEqual([call["id"] for call in tool_calls_of(retval[1])], ["a"])
        self.assertEqual(retval[2], answer)
        self.assertEqual(len(tool_calls_of(partly)), 2, "the caller's message must not be modified")

        unanswered = tool_calls_message("a")
        retval = pair_tool_messages([self.user, unanswered, self.user])
        self.assertNotIn("tool_calls", retval[1])
        self.assertEqual(content_of(retval[1]), "")

    def test_reply_to_another_call_is_removed(self):
        """Test that a tool reply that answers no tool call of the preceding assistant message is removed."""
        messages: list[SmarterThreadMessage] = [
            tool_calls_message("a"),
            tool_message("A", tool_call_id="a"),
            tool_message("Z", tool_call_id="z"),
        ]
        self.assertEqual(pair_tool_messages(messages), messages[:2])


class TestPendingToolCalls(SmarterTestBase):
    """Test pending_tool_calls() and tool_rounds_since_user(), which a prompt that waits for the user's confirmation reads."""

    user = user_message("Tell me about Smarter")
    reply = assistant_message("Smarter is a platform.")

    def test_unanswered_calls(self):
        """Test that the calls of the last round that no tool message answers are pending, in order, past the notes."""
        messages: list[SmarterThreadMessage] = [
            self.user,
            tool_calls_message("a", "b", "c"),
            note_message("Tool called: a"),
            tool_message("A", tool_call_id="a"),
            note_message("Waiting for you to allow b."),
        ]
        pending = [call["id"] for call in pending_tool_calls(messages)]
        self.assertEqual(pending, ["b", "c"])

    def test_nothing_pending(self):
        """Test that nothing is pending when every call is answered, the LLM answered, or the user wrote."""
        answered: list[SmarterThreadMessage] = [self.user, tool_calls_message("a"), tool_message("A", tool_call_id="a")]
        self.assertEqual(pending_tool_calls(answered), [])
        self.assertEqual(pending_tool_calls([self.user, self.reply]), [])
        self.assertEqual(pending_tool_calls([tool_calls_message("a"), self.user]), [])
        self.assertEqual(pending_tool_calls([]), [])

    def test_tool_rounds_since_user(self):
        """Test that the tool rounds are counted from the last user message."""
        messages: list[SmarterThreadMessage] = [
            tool_calls_message("old"),
            tool_message("OLD", tool_call_id="old"),
            self.user,
            tool_calls_message("a"),
            tool_message("A", tool_call_id="a"),
            tool_calls_message("b"),
        ]
        self.assertEqual(tool_rounds_since_user(messages), 2)
        self.assertEqual(tool_rounds_since_user([self.user]), 0)
