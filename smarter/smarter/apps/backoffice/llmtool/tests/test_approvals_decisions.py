"""Test smarter.apps.backoffice.llmtool.approvals.decisions: the one writer of every decision, and what it finishes."""

from unittest import mock

from waffle.testutils import override_switch

from smarter.apps.backoffice.llmtool.approvals import decisions
from smarter.apps.backoffice.llmtool.approvals.context import (
    ApprovalDecision,
    ApprovalRunContext,
    current_approval_decision,
)
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.signals import (
    tool_call_approval_approved,
    tool_call_approval_failed,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.secret.models import Secret
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base_classes import ApprovalsTestBase

FINISHED = {"statusCode": 200, "body": "{}"}
"""The response of a prompt that the decision finished."""


class TestApprovalDecisions(ApprovalsTestBase):
    """A request is decided once, its prompt finishes with the decision, and the journal records the end result."""

    def test_claim_only_a_pending_request(self):
        """The first decision wins; a second, or one of a request that doesn't exist, does nothing."""
        approval = self.pending_approval()
        claimed = decisions.claim(approval.pk, ToolCallApproval.Status.APPROVED, self.admin_user.pk, "fine")
        self.assertIsNotNone(claimed)
        approval.refresh_from_db()
        self.assertEqual(approval.status, ToolCallApproval.Status.APPROVED)
        self.assertEqual(approval.decided_by, self.admin_user)
        self.assertEqual(approval.reason, "fine")
        self.assertIsNotNone(approval.decided_at)
        self.assertIsNone(decisions.claim(approval.pk, ToolCallApproval.Status.DENIED, self.admin_user.pk, ""))
        self.assertIsNone(decisions.claim(0, ToolCallApproval.Status.DENIED, None, ""))

    @override_switch(SmarterWaffleSwitches.ENABLE_JOURNAL, active=True)
    def test_decide_finishes_the_prompt_and_journals_it(self):
        """An approval finishes the prompt, forgets the run context, and journals one APPROVE entry."""
        approval = self.pending_approval(run_context={"end_user_key": "k"}, end_user_id=b"x")
        with (
            mock.patch.object(decisions, "finish_prompt", return_value=FINISHED) as finish,
            mock.patch.object(tool_call_approval_approved, "send") as approved,
        ):
            self.assertTrue(decisions.decide(approval.pk, ToolCallApproval.Status.APPROVED, self.admin_user.pk))
        approved.assert_called_once()
        self.assertEqual(approved.call_args.kwargs["sender"], decisions.decide)
        self.assertEqual(approved.call_args.kwargs["approval"].pk, approval.pk)
        decision = finish.call_args.args[1]
        self.assertEqual(decision, ApprovalDecision("call_1", ToolCallApproval.Status.APPROVED, ""))
        approval.refresh_from_db()
        self.assertEqual(approval.status, ToolCallApproval.Status.APPROVED)
        self.assertIsNone(approval.run_context)
        self.assertIsNone(approval.end_user_id)
        entries = self.journal_tasks["create_journal_entry"].delay.call_args_list
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].args[0]["command"], SmarterJournalCliCommands.APPROVE.value)
        self.assertEqual(entries[0].args[0]["request"]["toolCallId"], "call_1")
        # a second decision does nothing.
        with mock.patch.object(decisions, "finish_prompt") as finish_again:
            self.assertFalse(decisions.decide(approval.pk, ToolCallApproval.Status.DENIED, self.admin_user.pk))
        finish_again.assert_not_called()

    @override_switch(SmarterWaffleSwitches.ENABLE_JOURNAL, active=True)
    def test_a_denial_is_journaled_as_reject(self):
        """A denial, a cancel or an expiry is journaled as REJECT."""
        approval = self.pending_approval()
        with mock.patch.object(decisions, "finish_prompt", return_value=FINISHED):
            decisions.decide(approval.pk, ToolCallApproval.Status.DENIED, self.admin_user.pk, "no")
        entries = self.journal_tasks["create_journal_entry"].delay.call_args_list
        self.assertEqual(entries[0].args[0]["command"], SmarterJournalCliCommands.REJECT.value)

    def test_a_prompt_that_fails_marks_the_request_failed(self):
        """A prompt that can't finish marks the request failed, keeps the approver's note as written, and forgets its context."""
        approval = self.pending_approval(run_context={"end_user_key": "k"})
        with (
            mock.patch.object(decisions, "finish_prompt", side_effect=ValueError("details")),
            mock.patch.object(tool_call_approval_failed, "send") as failed,
        ):
            self.assertTrue(
                decisions.decide(approval.pk, ToolCallApproval.Status.APPROVED, self.admin_user.pk, "Go ahead.")
            )
        failed.assert_called_once()
        self.assertEqual(failed.call_args.kwargs["approval"].pk, approval.pk)
        approval.refresh_from_db()
        self.assertEqual(approval.status, ToolCallApproval.Status.FAILED)
        self.assertEqual(approval.reason, "Go ahead.")
        self.assertIsNone(approval.run_context)

    def test_finish_prompt_runs_inside_the_decision(self):
        """The prompt is sent as the requester, with the decision current, and the end user decrypted."""
        token = Secret.encrypt("visitor-42")
        approval = self.pending_approval(
            run_context={"end_user_key": "key-1", "shows_content_choices": True}, end_user_id=token
        )
        decision = ApprovalDecision("call_1", ToolCallApproval.Status.APPROVED)
        seen: dict = {}

        def send_decision(**kwargs):
            seen["decision"] = current_approval_decision()
            seen.update(kwargs)
            return FINISHED

        target = "smarter.apps.frontoffice.llmclient.prompting.in_process.send_decision"
        with mock.patch(target, side_effect=send_decision):
            response = decisions.finish_prompt(approval, decision)
        self.assertEqual(response, FINISHED)
        self.assertEqual(seen["decision"], decision)
        self.assertEqual(seen["acting"], self.non_admin_user)
        self.assertEqual(seen["end_user"].user_id, "visitor-42")
        self.assertEqual(seen["end_user"].key, "key-1")
        self.assertTrue(seen["shows_content_choices"])
        self.assertIsNone(seen["prompting_user_profile"])
        self.assertIsNone(current_approval_decision())

    def test_finish_prompt_hands_over_the_tokens_of_the_model_call(self):
        """The decision carries the tokens that the request kept, of the model call that chose the tool."""
        tokens = {"prompt_tokens": 666, "completion_tokens": 23, "total_tokens": 689}
        approval = self.pending_approval(run_context=tokens)
        seen: dict = {}

        def send_decision(**kwargs):
            seen["decision"] = current_approval_decision()
            return FINISHED

        target = "smarter.apps.frontoffice.llmclient.prompting.in_process.send_decision"
        with mock.patch(target, side_effect=send_decision):
            decisions.finish_prompt(approval, ApprovalDecision("call_1", ToolCallApproval.Status.APPROVED))
        decision = seen["decision"]
        self.assertEqual(decision.prompt_tokens, 666)
        self.assertEqual(decision.completion_tokens, 23)
        self.assertEqual(decision.total_tokens, 689)

    def test_decrypted_end_user(self):
        """An anonymous session has no end user."""
        approval = self.pending_approval()
        self.assertIsNone(decisions.decrypted_end_user(approval, ApprovalRunContext()))

    def test_decider(self):
        """Only an approver decides, and only while the request waits."""
        approval = self.pending_approval()
        self.assertTrue(decisions.decider(self.admin_user, approval))
        self.assertFalse(decisions.decider(self.non_admin_user, approval))
        ToolCallApproval.objects.filter(pk=approval.pk).update(status=ToolCallApproval.Status.EXPIRED)
        approval.refresh_from_db()
        self.assertFalse(decisions.decider(self.admin_user, approval))


class TestDecidedSignals(ApprovalsTestBase):
    """Each status that ends a request has the signal that its decision sends."""

    def test_each_decided_status_has_its_signal(self):
        """Approved, denied and expired each send their own signal; failed is sent by mark_failed."""
        statuses = set(decisions.DECIDED_SIGNALS)
        expected = {
            ToolCallApproval.Status.APPROVED,
            ToolCallApproval.Status.DENIED,
            ToolCallApproval.Status.EXPIRED,
        }
        self.assertEqual(statuses, expected)
        self.assertEqual(len(set(decisions.DECIDED_SIGNALS.values())), 3)
