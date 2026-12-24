"""Test smarter.apps.backoffice.llmtool.approvals.contract: the Approvals page api's models and committed schema."""

from typing import get_args

from smarter.apps.backoffice.llmtool.approvals.contract import (
    SCHEMA_PATH,
    ToolCallApprovalItem,
    ToolCallApprovalStatus,
    contract_schema_json,
)
from smarter.apps.backoffice.llmtool.models import ToolCallApproval

from .base_classes import ApprovalsTestBase


class TestApprovalsContract(ApprovalsTestBase):
    """The committed schema is current, the statuses match the model's, and an item is built from a row."""

    def test_the_committed_schema_is_current(self):
        """Run make tool-call-approvals-contract when this fails."""
        self.assertEqual(SCHEMA_PATH.read_text(encoding="utf-8"), contract_schema_json())

    def test_statuses_match_the_model(self):
        """The contract's statuses are the model's choices."""
        self.assertEqual(set(get_args(ToolCallApprovalStatus)), set(ToolCallApproval.Status.values))

    def test_from_model(self):
        """An item has the request's fields, camel-cased, and no secret of the session."""
        approval = self.pending_approval()
        item = ToolCallApprovalItem.from_model(approval, can_decide=True).to_json()
        self.assertEqual(item["id"], approval.pk)
        self.assertEqual(item["resource"], "mail")
        self.assertEqual(item["requestedBy"], self.non_admin_user.username)
        self.assertIsNone(item["decidedBy"])
        self.assertTrue(item["canDecide"])
        self.assertNotIn("endUserId", item)
        self.assertNotIn("runContext", item)
