"""Test the Celery tasks that send an action's email and post its Slack message."""

from unittest.mock import patch

from smarter.apps.backoffice.llmtool.tasks import actions
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestActionTasks(SmarterTestBase):
    """Test the tasks, run in place."""

    def test_it_sends_the_email(self):
        with patch.object(actions, "send_email", return_value=True) as send_email:
            sent = actions.send_action_email.run(4, 11, "A seat", "Please call.")
        self.assertTrue(sent)
        send_email.assert_called_once_with(4, "A seat", "Please call.")

    def test_it_posts_the_slack_message(self):
        with patch.object(actions, "post_slack_message", return_value=True) as post:
            posted = actions.post_action_slack_message.run(4, 11, "Sam asks for a callback.")
        self.assertTrue(posted)
        post.assert_called_once_with(4, "Sam asks for a callback.")
