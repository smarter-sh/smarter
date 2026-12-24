"""Test posting an action's Slack message to the channel of its LLMClient's manifest."""

from unittest.mock import patch

from smarter.apps.backoffice.llmtool.actions.slack import post_action_slack_message
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings

MODULE = "smarter.apps.backoffice.llmtool.actions.slack"
"""The module under test."""


class TestPostActionSlackMessage(TestAccountMixin):
    """Test the Slack message of an action, which the worker posts."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_action_slack_{self.hash_suffix}",
            user_profile=self.user_profile,
            actions={"slack": {"channel": "registrar"}},
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        allowed = smarter_settings.model_copy(update={"subsystem_slack_action_channels": ["registrar"]})
        self.enterContext(patch(f"{MODULE}.smarter_settings", allowed))
        self.infrastructure = self.enterContext(patch(f"{MODULE}.infrastructure"))

    def test_the_message_goes_to_the_manifests_channel(self):
        """The text is escaped, so that it can't mention the whole channel."""
        posted = post_action_slack_message(self.llmclient.pk, "Sam asks for a callback. <!channel> & thanks")
        self.assertTrue(posted)
        self.infrastructure.slack.post_message.assert_called_once_with(
            "registrar", "Sam asks for a callback. &lt;!channel&gt; &amp; thanks"
        )

    def test_slack_refused_it(self):
        self.infrastructure.slack.post_message.return_value = None
        self.assertFalse(post_action_slack_message(self.llmclient.pk, "Hi."))

    def test_nothing_is_posted_when_the_manifest_or_the_platform_changed(self):
        """An LLMClient that is gone, no longer posts, or names a channel that is no longer allowed posts nothing."""
        self.assertIsNone(post_action_slack_message(0, "Hi."))
        no_channels = smarter_settings.model_copy(update={"subsystem_slack_action_channels": []})
        with patch(f"{MODULE}.smarter_settings", no_channels):
            self.assertIsNone(post_action_slack_message(self.llmclient.pk, "Hi."))
        LLMClient.objects.filter(pk=self.llmclient.pk).update(actions={"maxPerConversation": 3})
        self.assertIsNone(post_action_slack_message(self.llmclient.pk, "Hi."))
        self.infrastructure.slack.post_message.assert_not_called()
