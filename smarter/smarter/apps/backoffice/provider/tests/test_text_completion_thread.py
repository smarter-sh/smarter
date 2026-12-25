"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.thread`."""

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import cast
from unittest import TestCase
from unittest.mock import patch

import smarter_types.messages
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.provider.services.text_completion.lib import thread
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    assistant_message,
    assistant_message_of,
    reply_message,
    user_message,
)


class TestThreadTypes(TestCase):
    """Test that the thread's message types are smarter-types', which the Smarter Python SDK shares."""

    def test_types_are_smarter_types(self):
        """Each type is re-exported, not redefined, so that the platform and the SDK agree."""
        names = [
            "SmarterErrorMessageParam",
            "SmarterNoteMessageParam",
            "SmarterThreadMessage",
            "SmarterToolMessageParam",
        ]
        for name in names:
            with self.subTest(name=name):
                self.assertIs(getattr(thread, name), getattr(smarter_types.messages, name))
                self.assertIn(name, thread.__all__)


class TestNoteMessage(TestCase):
    """Test that note_message() builds a note, or an error, and refuses any other role."""

    def test_a_note(self):
        """By default, the message is a note."""
        message = thread.note_message("Tool called: a")
        self.assertEqual(message[OpenAIMessageKeys.MESSAGE_ROLE_KEY], OpenAIMessageKeys.SMARTER_MESSAGE_KEY)
        self.assertEqual(message[OpenAIMessageKeys.MESSAGE_CONTENT_KEY], "Tool called: a")
        self.assertNotIn(OpenAIMessageKeys.SMARTER_SOURCE_KEY, message)

    def test_a_note_that_names_its_source(self):
        """A note may name what wrote it, for Smarter Chat's style of that source's notes."""
        message = thread.note_message("Smarter asked step lists.", source="interview")
        self.assertEqual(message.get(OpenAIMessageKeys.SMARTER_SOURCE_KEY), "interview")

    def test_an_error(self):
        """With the error role, the message is an error."""
        message = thread.note_message("it failed", role=OpenAIMessageKeys.SMARTER_ERROR_KEY)
        self.assertEqual(message[OpenAIMessageKeys.MESSAGE_ROLE_KEY], OpenAIMessageKeys.SMARTER_ERROR_KEY)
        self.assertEqual(message[OpenAIMessageKeys.MESSAGE_CONTENT_KEY], "it failed")

    def test_another_role_is_refused(self):
        """An OpenAI role is not one of Smarter's own, so it is refused."""
        with self.assertRaises(SmarterValueError):
            thread.note_message("hi", role=OpenAIMessageKeys.USER_MESSAGE_KEY)


class TestMessageIds(TestCase):
    """Test the ids of the LLM's messages, which a person's feedback names."""

    def test_only_the_llms_messages_get_an_id(self):
        question = user_message("hi")
        self.assertIs(thread.identified(question), question)
        self.assertEqual(thread.message_id_of(question), "")
        first = thread.identified(assistant_message("hello"))
        second = thread.identified(assistant_message("hello"))
        self.assertRegex(thread.message_id_of(first), "^[0-9a-f]{32}$")
        self.assertNotEqual(thread.message_id_of(first), thread.message_id_of(second))
        self.assertIs(thread.identified(first), first)

    def test_the_llm_never_sees_it(self):
        message = thread.marked(thread.identified(assistant_message("hello")), True)
        self.assertEqual(thread.without_bookkeeping(message), assistant_message("hello"))


class TestSentAt(TestCase):
    """Test the time that Smarter Chat displays beside a message."""

    def test_a_new_message_keeps_its_time(self):
        """A message gets the time when a prompt adds it, and keeps it in every later prompt."""
        with patch.object(thread.timezone, "now", return_value=datetime(2026, 12, 24, 20, 1, tzinfo=timezone.utc)):
            message = thread.marked(user_message("hi"), True)
        fields = cast(Mapping[str, object], message)
        self.assertEqual(fields[OpenAIMessageKeys.SMARTER_SENT_AT_KEY], "2026-12-24T20:01:00+00:00")
        self.assertEqual(thread.marked(thread.marked(message, False), True), message)
        self.assertEqual(thread.without_bookkeeping(message), user_message("hi"))

    def test_an_older_message_has_none(self):
        self.assertNotIn(OpenAIMessageKeys.SMARTER_SENT_AT_KEY, thread.marked(user_message("hi"), False))


class TestUsage(TestCase):
    """Test the token counts that an assistant message that calls tools keeps, for a call that runs later."""

    def calling_message(self):
        """Return the LLM's message that calls one tool, with the id call_add."""
        function = Function(name="add_numbers", arguments="{}")
        tool_call = ChatCompletionMessageToolCall(id="call_add", type="function", function=function)
        message = assistant_message_of(reply_message(tool_calls=[tool_call]))
        return message

    def test_the_message_that_made_the_call_has_its_counts(self):
        usage = CompletionUsage(prompt_tokens=666, completion_tokens=23, total_tokens=689)
        message = thread.with_usage(self.calling_message(), usage)
        messages = [user_message("add 2 and 3"), message]
        self.assertEqual(thread.calling_message_usage(messages, "call_add"), usage)
        self.assertIsNone(thread.calling_message_usage(messages, "call_other"))

    def test_an_older_thread_has_none(self):
        messages = [user_message("add 2 and 3"), self.calling_message()]
        self.assertIsNone(thread.calling_message_usage(messages, "call_add"))

    def test_the_llm_never_sees_them(self):
        usage = CompletionUsage(prompt_tokens=1, completion_tokens=2, total_tokens=3)
        message = self.calling_message()
        counted = thread.with_usage(message, usage)
        self.assertEqual(thread.without_bookkeeping(counted), message)


class TestContextSize(TestCase):
    """Test the size of the request that wrote one of the LLM's messages, from which later requests learn the ratio."""

    def test_the_size_is_kept(self):
        size = thread.ContextSize(characters=3_000, prompt_tokens=1_000)
        message = thread.with_context_size(assistant_message_of(reply_message("hello")), size)
        self.assertEqual(thread.context_size_of(message), size)

    def test_a_message_without_one(self):
        self.assertIsNone(thread.context_size_of(user_message("hello")))

    def test_a_malformed_size_is_none(self):
        # deliberately invalid input: the counts aren't integers.
        malformed = {
            **assistant_message_of(reply_message("hello")),
            OpenAIMessageKeys.SMARTER_CONTEXT_KEY: {"characters": "many"},
        }
        self.assertIsNone(thread.context_size_of(malformed))  # type: ignore[arg-type]
        malformed = {
            **assistant_message_of(reply_message("hello")),
            OpenAIMessageKeys.SMARTER_CONTEXT_KEY: {"characters": 3, "prompt_tokens": None},
        }
        self.assertIsNone(thread.context_size_of(malformed))  # type: ignore[arg-type]

    def test_the_llm_never_sees_it(self):
        message = assistant_message_of(reply_message("hello"))
        measured = thread.with_context_size(message, thread.ContextSize(characters=3, prompt_tokens=1))
        self.assertEqual(thread.without_bookkeeping(measured), message)


class TestCompactionRecord(TestCase):
    """Test the record of a compaction, which its note keeps."""

    def test_the_record_is_kept(self):
        note = thread.with_compaction(thread.note_message("compacted"), {"version": 1})
        self.assertEqual(thread.compaction_of(note), {"version": 1})

    def test_a_note_without_one(self):
        self.assertIsNone(thread.compaction_of(thread.note_message("hello")))

    def test_only_a_note_has_one(self):
        message = thread.with_compaction(user_message("hello"), {"version": 1})
        self.assertIsNone(thread.compaction_of(message))

    def test_the_llm_never_sees_it(self):
        note = thread.note_message("compacted")
        recorded = thread.with_compaction(note, {"version": 1})
        self.assertEqual(thread.without_bookkeeping(recorded), note)
