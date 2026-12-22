"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.thread`."""

from unittest import TestCase

import smarter_types.messages

from smarter.apps.backoffice.provider.services.text_completion.lib import thread
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message, user_message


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
