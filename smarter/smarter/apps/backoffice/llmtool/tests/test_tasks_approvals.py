"""Test smarter.apps.backoffice.llmtool.tasks.approvals: record, decide and expire requests for approval."""

from datetime import timedelta
from unittest import mock

from django.utils import timezone

from smarter.apps.backoffice.llmtool.approvals.context import (
    EXPIRED,
    ApprovalRunContext,
)
from smarter.apps.backoffice.llmtool.approvals.requests import ToolCallApprovalRequest
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.tasks import approvals as tasks

from .base_classes import ApprovalsTestBase


class TestApprovalTasks(ApprovalsTestBase):
    """The tasks record a request and email it once, pass a decision on, and deny what waited too long."""

    def test_record_tool_call_approval(self):
        """The request is recorded and emailed; a retry of the same task sends no second email."""
        request = ToolCallApprovalRequest(
            prompt_id=self.prompt.pk,
            account_id=self.account.pk,
            tool_call_id="call_1",
            function_name="send_email",
            tool_name="send_email",
            approver_ids=[self.admin_user.pk],
            expires_at=timezone.now() + timedelta(hours=1),
            run_context=ApprovalRunContext(),
        )
        with mock.patch.object(tasks, "notify_approvers", return_value=1) as notify:
            approval_id = tasks.record_tool_call_approval(request.model_dump(mode="json"))
            again = tasks.record_tool_call_approval(request.model_dump(mode="json"))
        self.assertEqual(ToolCallApproval.objects.get(prompt=self.prompt).pk, approval_id)
        self.assertIsNone(again)
        notify.assert_called_once()

    def test_decide_tool_call_approval(self):
        """The task passes the decision to decide()."""
        with mock.patch.object(tasks, "decide", return_value=True) as decide:
            self.assertTrue(tasks.decide_tool_call_approval(7, "approved", 3, "ok"))
        decide.assert_called_once_with(7, "approved", 3, "ok")

    def test_expire_tool_call_approvals(self):
        """Each request past its expiry is decided as expired; one that still has time, or was decided, isn't."""
        overdue = self.pending_approval("call_overdue", expires_at=timezone.now() - timedelta(minutes=1))
        self.pending_approval("call_waiting")
        self.pending_approval(
            "call_decided",
            expires_at=timezone.now() - timedelta(minutes=1),
            status=ToolCallApproval.Status.APPROVED,
        )
        with mock.patch.object(tasks, "decide", return_value=True) as decide:
            expired = tasks.expire_tool_call_approvals()
        self.assertEqual(expired, [overdue.pk])
        decide.assert_called_once_with(overdue.pk, ToolCallApproval.Status.EXPIRED, None, EXPIRED)
