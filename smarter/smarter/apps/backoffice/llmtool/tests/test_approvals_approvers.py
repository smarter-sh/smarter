"""Test smarter.apps.backoffice.llmtool.approvals.approvers: which tools wait for an approver, and who approves."""

from datetime import datetime, timedelta, timezone

from smarter.apps.backoffice.llmtool.approvals.approvers import (
    approvers_for,
    denied_text,
    expires_at,
    llmclient_requires_approval,
    no_approver_text,
)
from smarter.apps.backoffice.llmtool.approvals.context import (
    CANCELLED,
    EXPIRED,
    ApprovalDecision,
)
from smarter.apps.core.account.models import User

from .base_classes import ApprovalsTestBase


class TestApprovers(ApprovalsTestBase):
    """The LLMClient's approval settings decide which tools wait, who decides, and for how long."""

    def test_llmclient_requires_approval(self):
        """The LLMClient's tools patterns match tool names; without settings, nothing waits."""
        self.assertFalse(llmclient_requires_approval(self.llmclient, "send_email"))
        self.set_approval({"tools": ["send_*", "delete_record"]})
        self.assertTrue(llmclient_requires_approval(self.llmclient, "send_email"))
        self.assertTrue(llmclient_requires_approval(self.llmclient, "delete_record"))
        self.assertFalse(llmclient_requires_approval(self.llmclient, "get_weather"))

    def test_the_admins_approve_by_default(self):
        """Without named approvers, the account's admins approve, and never the person who is chatting."""
        self.assertEqual(approvers_for(self.llmclient, None), [self.admin_user])
        self.assertEqual(approvers_for(self.llmclient, self.admin_user), [])

    def test_named_approvers(self):
        """Named approvers replace the admins, and only active users of the account count."""
        self.set_approval({"approvers": [self.non_admin_user.username]})
        self.assertEqual(approvers_for(self.llmclient, None), [self.non_admin_user])
        User.objects.filter(pk=self.non_admin_user.pk).update(is_active=False)
        self.addCleanup(User.objects.filter(pk=self.non_admin_user.pk).update, is_active=True)
        self.assertEqual(approvers_for(self.llmclient, None), [])

    def test_expires_at(self):
        """A request expires a day later by default, or after the LLMClient's expiresAfterHours."""
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(expires_at(self.llmclient, now), now + timedelta(hours=24))
        self.set_approval({"expiresAfterHours": 2})
        self.assertEqual(expires_at(self.llmclient, now), now + timedelta(hours=2))

    def test_texts(self):
        """The LLM reads why a call didn't run: nobody may approve it, an expiry, a cancel, or a denial and its note."""
        self.assertIn("send_email", no_approver_text("send_email"))
        expired = denied_text("send_email", ApprovalDecision("call_1", EXPIRED, EXPIRED))
        self.assertIn("in time", expired)
        cancelled = denied_text("send_email", ApprovalDecision("call_1", "denied", CANCELLED))
        self.assertIn("cancelled", cancelled)
        denied = denied_text("send_email", ApprovalDecision("call_1", "denied", ""))
        self.assertIn("An approver denied", denied)
        self.assertNotIn("note", denied)
        noted = denied_text("send_email", ApprovalDecision("call_1", "denied", "not today"))
        self.assertTrue(noted.endswith("The approver's note: not today"))
