"""Test :mod:`smarter.apps.provider.services.text_completion.lib.thread`."""

from unittest import TestCase

import smarter_types.messages

from smarter.apps.provider.services.text_completion.lib import thread
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.enum import OpenAIMessageKeys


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

    def test_an_error(self):
        """With the error role, the message is an error."""
        message = thread.note_message("it failed", role=OpenAIMessageKeys.SMARTER_ERROR_KEY)
        self.assertEqual(message[OpenAIMessageKeys.MESSAGE_ROLE_KEY], OpenAIMessageKeys.SMARTER_ERROR_KEY)
        self.assertEqual(message[OpenAIMessageKeys.MESSAGE_CONTENT_KEY], "it failed")

    def test_another_role_is_refused(self):
        """An OpenAI role is not one of Smarter's own, so it is refused."""
        with self.assertRaises(SmarterValueError):
            thread.note_message("hi", role=OpenAIMessageKeys.USER_MESSAGE_KEY)
