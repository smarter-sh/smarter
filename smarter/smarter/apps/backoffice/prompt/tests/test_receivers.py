"""Test :mod:`smarter.apps.backoffice.prompt.receivers`.

See :class:`smarter.lib.unittest.receivers.ReceiversTestMixin`.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.prompt import receivers
from smarter.common.utils import mask_identifier
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.receivers import ReceiversTestMixin


class TestPromptReceivers(ReceiversTestMixin, SmarterTestBase):
    """Call each receiver of the prompt app with mock arguments."""

    receivers_module = receivers

    def test_session_invoked_logs_at_debug(self):
        """A session that is invoked is logged at DEBUG, not INFO."""
        with patch.object(receivers, "logger") as mock_logger:
            # the receiver must log a session invoked without a request, which its annotation doesn't allow.
            receivers.handle_chat_session_invoked(sender=SmarterTestBase, instance=MagicMock(), request=None)
        mock_logger.debug.assert_called_once()
        mock_logger.info.assert_not_called()

    def test_chat_config_invoked_masks_the_session_key(self):
        """The config url's session_key, a credential for the chat, is logged masked (issue #1000)."""
        session_key = "0123456789abcdef" * 4
        instance = MagicMock(url=f"https://example.com/api/v1/llm-clients/abc/config/?session_key={session_key}")
        with patch.object(receivers, "logger") as mock_logger:
            receivers.handle_chat_config_invoked(sender=SmarterTestBase, instance=instance, request=None, data={})
        mock_logger.info.assert_called_once()
        logged = str(mock_logger.info.call_args)
        self.assertNotIn(session_key, logged)
        self.assertIn(mask_identifier(session_key), logged)

    def test_chat_config_invoked_does_not_log_the_conversation(self):
        """The configuration's fields are logged by name, and never its history, which people wrote."""
        text = "a private message"
        data = {"data": {"history": {"chat_history": [{"content": text}]}, "sandbox_mode": True}}
        with patch.object(receivers, "logger") as mock_logger:
            receivers.handle_chat_config_invoked(
                sender=SmarterTestBase, instance=MagicMock(url="https://example.com/config/"), request=None, data=data
            )
        mock_logger.debug.assert_called_once()
        logged = str(mock_logger.debug.call_args)
        self.assertIn("history", logged)
        self.assertNotIn(text, logged)
