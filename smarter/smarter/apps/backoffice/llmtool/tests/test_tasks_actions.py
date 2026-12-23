"""Test the Celery task that sends an action's email."""

from unittest.mock import patch

from smarter.apps.backoffice.llmtool.tasks import actions
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSendActionEmailTask(SmarterTestBase):
    """Test the task, run in place."""

    def test_it_sends_the_email(self):
        with patch.object(actions, "send_email", return_value=True) as send_email:
            sent = actions.send_action_email.run(4, 11, "A seat", "Please call.")
        self.assertTrue(sent)
        send_email.assert_called_once_with(4, "A seat", "Please call.")
