"""Test smarter.apps.backoffice.llmtool.approvals.context: a decision, and the context the worker finishes it in."""

from smarter.apps.backoffice.llmtool.approvals.context import (
    APPROVED,
    ApprovalDecision,
    ApprovalRunContext,
    approval_decision_context,
    current_approval_decision,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestApprovalContext(SmarterTestBase):
    """Only an approved decision allows the call, and the decision is current inside its context alone."""

    def test_allows(self):
        """An approval allows the call; a denial or an expiry doesn't."""
        self.assertTrue(ApprovalDecision("call_1", APPROVED).allows)
        self.assertFalse(ApprovalDecision("call_1", "denied").allows)
        self.assertFalse(ApprovalDecision("call_1", "expired").allows)

    def test_approval_decision_context(self):
        """The decision is current inside the block, and gone after it, even after an error."""
        decision = ApprovalDecision("call_1", APPROVED)
        self.assertIsNone(current_approval_decision())
        with approval_decision_context(decision):
            self.assertIs(current_approval_decision(), decision)
        self.assertIsNone(current_approval_decision())
        with self.assertRaises(RuntimeError), approval_decision_context(decision):
            raise RuntimeError("boom")
        self.assertIsNone(current_approval_decision())

    def test_run_context_defaults(self):
        """A run context without values is an anonymous prompt that nobody else pays for."""
        run_context = ApprovalRunContext()
        self.assertIsNone(run_context.prompting_user_profile_id)
        self.assertIsNone(run_context.smarter_api_key_id)
        self.assertEqual(run_context.end_user_key, "")
        self.assertFalse(run_context.shows_content_choices)
