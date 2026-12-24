"""Test :mod:`smarter.apps.backoffice.llmtool.receivers.approvals`.

See :class:`smarter.lib.unittest.receivers.ReceiversTestMixin`.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.llmtool.receivers import approvals
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.receivers import ReceiversTestMixin


class TestApprovalReceivers(ReceiversTestMixin, SmarterTestBase):
    """Call each receiver of a tool call's approval with mock arguments, and check what it logs."""

    receivers_module = approvals

    def test_a_request_is_logged_by_its_id_and_tool(self):
        """The log names the request and its tool, never its arguments or the approver's note."""
        approval = MagicMock()
        approval.pk = 42
        approval.tool_name = "send_email"
        approval.arguments = {"to": "someone@example.com"}
        approval.reason = "a private note"
        with patch.object(approvals, "logger") as mock_logger:
            approvals.handle_tool_call_approval_requested(sender=None, approval=approval)
            approvals.handle_tool_call_approval_approved(sender=None, approval=approval)
            approvals.handle_tool_call_approval_denied(sender=None, approval=approval)
        self.assertEqual(mock_logger.info.call_count, 3)
        text = str(mock_logger.mock_calls)
        self.assertIn("42", text)
        self.assertIn("send_email", text)
        self.assertNotIn("someone@example.com", text)
        self.assertNotIn("a private note", text)
