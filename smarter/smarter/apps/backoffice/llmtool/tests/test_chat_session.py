"""Test smarter.apps.backoffice.llmtool.chat_session: the chat session whose prompt the LLM's tools are answering."""

from smarter.apps.backoffice.llmtool.chat_session import (
    chat_session_context,
    current_chat_session_id,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestChatSession(SmarterTestBase):
    """The chat session's id is set for the length of a block, and restored after it."""

    def test_outside_a_prompt(self):
        """Outside a prompt there is no chat session."""
        self.assertIsNone(current_chat_session_id())

    def test_inside_a_prompt(self):
        """Inside the block, the tools read the session's id, and after it, the one before."""
        with chat_session_context(42):
            self.assertEqual(current_chat_session_id(), 42)
            with chat_session_context(None):
                self.assertIsNone(current_chat_session_id())
            self.assertEqual(current_chat_session_id(), 42)
        self.assertIsNone(current_chat_session_id())

    def test_restored_after_an_error(self):
        """A prompt that raises still leaves no session behind."""
        with self.assertRaises(RuntimeError):
            with chat_session_context(7):
                raise RuntimeError("the LLM is down")
        self.assertIsNone(current_chat_session_id())
