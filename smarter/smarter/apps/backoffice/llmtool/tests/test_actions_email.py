"""Test sending an action's email to the addresses of its LLMClient's manifest."""

from unittest.mock import patch

from smarter.apps.backoffice.llmtool.actions.email import (
    action_subject,
    send_action_email,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient

INFRASTRUCTURE = "smarter.apps.backoffice.llmtool.actions.email.infrastructure"
"""The email service's facade, as the module imports it."""


class TestSendActionEmail(TestAccountMixin):
    """Test the email of an action, which the worker sends."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_action_email_{self.hash_suffix}",
            user_profile=self.user_profile,
            actions={"email": {"to": ["help@example.com", "desk@example.com"], "subjectPrefix": "[Stackademy]"}},
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)

    def test_action_subject(self):
        self.assertEqual(action_subject("[Stackademy]", "A seat"), "[Stackademy] A seat")
        self.assertEqual(action_subject("", "A seat"), "A seat")

    def test_the_email_goes_to_the_manifests_addresses(self):
        """No copy goes to the platform's admin."""
        with patch(INFRASTRUCTURE) as infrastructure:
            infrastructure.email.send_email.return_value = True
            sent = send_action_email(self.llmclient.pk, "A seat in Python 101", "Please call.")
        self.assertTrue(sent)
        infrastructure.email.send_email.assert_called_once_with(
            subject="[Stackademy] A seat in Python 101",
            body="Please call.",
            to=["help@example.com", "desk@example.com"],
            bcc_admin=False,
        )

    def test_nothing_is_sent_when_the_manifest_changed(self):
        """An LLMClient that is gone, or no longer sends email, sends nothing."""
        with patch(INFRASTRUCTURE) as infrastructure:
            self.assertIsNone(send_action_email(0, "A seat", "Please call."))
            LLMClient.objects.filter(pk=self.llmclient.pk).update(actions={"maxPerConversation": 3})
            self.assertIsNone(send_action_email(self.llmclient.pk, "A seat", "Please call."))
            LLMClient.objects.filter(pk=self.llmclient.pk).update(actions=None)
            self.assertIsNone(send_action_email(self.llmclient.pk, "A seat", "Please call."))
        infrastructure.email.send_email.assert_not_called()
