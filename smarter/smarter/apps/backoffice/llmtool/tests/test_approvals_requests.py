"""Test smarter.apps.backoffice.llmtool.approvals.requests: recording a request and emailing its approvers."""

from datetime import timedelta
from unittest import mock

from django.utils import timezone

from smarter.apps.backoffice.llmtool.approvals.context import (
    WAITS_FOR_APPROVER,
    ApprovalRunContext,
)
from smarter.apps.backoffice.llmtool.approvals.requests import (
    ToolCallApprovalRequest,
    approvals_page_url,
    confirmation_of,
    notification_body,
    notify_approvers,
    pending_approval_of,
    record_request,
)
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.signals import tool_call_approval_requested
from smarter.apps.core.account.models import User
from smarter.lib.typing import required

from .base_classes import ApprovalsTestBase


class TestApprovalRequests(ApprovalsTestBase):
    """A request is recorded once, its approvers are emailed a link, and the chat learns of it."""

    def request(self, tool_call_id: str = "call_1") -> ToolCallApprovalRequest:
        """Return a request for the test session, as the harness queues it."""
        request = ToolCallApprovalRequest(
            prompt_id=self.prompt.pk,
            account_id=self.account.pk,
            tool_call_id=tool_call_id,
            function_name="send_email",
            tool_name="send_email",
            resource_name="mail",
            arguments={"to": "someone"},
            requested_by_id=self.non_admin_user.pk,
            approver_ids=[self.admin_user.pk],
            expires_at=timezone.now() + timedelta(hours=1),
            run_context=ApprovalRunContext(end_user_key="abc"),
            end_user_id="encrypted",
        )
        return request

    def test_record_request(self):
        """The row has the request's fields and approvers, and a second recording of the same call does nothing."""
        with mock.patch.object(tool_call_approval_requested, "send") as requested:
            approval = record_request(self.request())
        self.assertIsNotNone(approval)
        assert approval is not None
        requested.assert_called_once_with(sender=record_request, approval=approval)
        approval.refresh_from_db()
        self.assertEqual(approval.status, ToolCallApproval.Status.PENDING)
        self.assertEqual(approval.arguments, {"to": "someone"})
        self.assertEqual(list(approval.approvers.all()), [self.admin_user])
        run_context = required(approval.run_context, "run_context")
        self.assertEqual(run_context["end_user_key"], "abc")
        end_user_id = required(approval.end_user_id, "end_user_id")
        self.assertEqual(bytes(end_user_id), b"encrypted")
        with mock.patch.object(tool_call_approval_requested, "send") as requested_again:
            self.assertIsNone(record_request(self.request()))
        requested_again.assert_not_called()
        self.assertEqual(ToolCallApproval.objects.filter(prompt=self.prompt).count(), 1)

    def test_approvals_page_url(self):
        """The email links to the console's Approvals page, on the platform's own domain."""
        url = approvals_page_url()
        self.assertTrue(url.endswith("/llm-tools/approvals/"))
        self.assertTrue(url.startswith("http"))

    def test_notification_body_escapes_names(self):
        """A hostile tool name can't inject html into the email, and the arguments are never in it."""
        approval = self.pending_approval(tool_name="<script>x</script>", arguments={"secret": "s3cr3t"})
        body = notification_body(approval, "https://example.com/llm-tools/approvals/")
        self.assertIn("&lt;script&gt;", body)
        self.assertNotIn("<script>", body)
        self.assertNotIn("s3cr3t", body)
        self.assertIn("of mail", body)

    def test_notify_approvers(self):
        """Each approver with an email is sent one, and the subject holds no line break."""
        approval = self.pending_approval(tool_name="send\nemail")
        no_email = User.objects.create(username=f"no_email_{self.hash_suffix}", email="")
        self.addCleanup(no_email.delete)
        approval.approvers.add(no_email)
        target = "smarter.apps.backoffice.llmtool.approvals.requests.infrastructure"
        with mock.patch(target) as infrastructure:
            infrastructure.email.send_email.return_value = True
            sent = notify_approvers(approval)
        self.assertEqual(sent, 1)
        kwargs = infrastructure.email.send_email.call_args.kwargs
        self.assertEqual(kwargs["to"], self.admin_user.email)
        self.assertEqual(kwargs["subject"], "Approval needed: send email")
        self.assertTrue(kwargs["html"])

    def test_pending_approval_of(self):
        """The session's newest request that waits is found; a decided one isn't."""
        self.assertIsNone(pending_approval_of(self.prompt.pk))
        approval = self.pending_approval()
        self.assertEqual(pending_approval_of(self.prompt.pk), approval)
        ToolCallApproval.objects.filter(pk=approval.pk).update(status=ToolCallApproval.Status.DENIED)
        self.assertIsNone(pending_approval_of(self.prompt.pk))

    def test_confirmation_of(self):
        """The chat is told what waits, for an approver, and until when."""
        approval = self.pending_approval()
        confirmation = confirmation_of(approval)
        self.assertEqual(confirmation.toolCallId, "call_1")
        self.assertEqual(confirmation.server, "mail")
        self.assertEqual(confirmation.tool, "send_email")
        self.assertEqual(confirmation.arguments, {"to": "someone"})
        self.assertEqual(confirmation.waitsFor, WAITS_FOR_APPROVER)
        self.assertEqual(confirmation.expiresAt, approval.expires_at)
