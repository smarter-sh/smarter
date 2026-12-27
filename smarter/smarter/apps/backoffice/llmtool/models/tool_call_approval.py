"""
A tool call that waits for an approver: the request, while it waits, and its decision.

When the LLM calls a tool whose calls an approver must allow (see :mod:`smarter.apps.backoffice.llmtool.approvals`),
the prompt stops with the call unanswered, and a :class:`ToolCallApproval` row records the request: the call, exactly
as it will run, who may decide it, until when, and what continuing the prompt needs. An approver's decision, the
person's cancellation, or the request's expiry, decides it once, and the prompt then finishes in a Celery worker.

The row holds the wait. The journal records only its end: who decided what, when, and the call's result.
"""

from typing import Optional

from django.db import models

from smarter.apps.core.account.models import Account, User
from smarter.lib import json
from smarter.lib.django.models import TimestampedModel


class ToolCallApproval(TimestampedModel):
    """
    A request for an approver to allow or deny one tool call, from the prompt that waits for the decision.

    See the module's docstring.
    """

    class Status(models.TextChoices):
        """The state of a request for approval: it waits, or it was decided, and how."""

        PENDING = "pending", "Pending"
        """It waits for a decision."""

        APPROVED = "approved", "Approved"
        """A person approved the call."""

        DENIED = "denied", "Denied"
        """A person denied the call."""

        EXPIRED = "expired", "Expired"
        """Nobody decided in time."""

        FAILED = "failed", "Failed"
        """The conversation could not be continued after the decision."""

    # pylint: disable=C0115
    class Meta:
        verbose_name = "Tool Call Approval"
        verbose_name_plural = "Tool Call Approvals"
        constraints = [
            models.UniqueConstraint(fields=["prompt", "tool_call_id"], name="llmtool_toolcallapproval_unique"),
        ]
        indexes = [
            models.Index(fields=["status", "expires_at"], name="llmtool_approval_status_idx"),
        ]

    #: The chat session whose prompt waits.
    prompt = models.ForeignKey("prompt.Prompt", on_delete=models.CASCADE, related_name="tool_call_approvals")

    #: The account of the session's LLMClient, whose approvers decide.
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="tool_call_approvals")

    #: The id of the LLM's tool call, which the session's thread leaves unanswered until the decision.
    tool_call_id = models.CharField(max_length=255)

    #: The function that the LLM called, e.g. ``mcp12_issue_refund``.
    function_name = models.CharField(max_length=255)

    #: The tool's name, as people know it, e.g. ``issue_refund``.
    tool_name = models.CharField(max_length=255)

    #: The name of the resource that offers the tool, e.g. its MCPClient's.
    resource_name = models.CharField(max_length=255, blank=True, default="")

    #: The call's arguments, as the Guardrails left them: exactly what runs if it is approved.
    arguments = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    #: The signed-in user who was chatting, or None for an anonymous visitor. They may cancel, never approve.
    requested_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="tool_call_approvals_requested"
    )

    #: The users who may decide the request.
    approvers = models.ManyToManyField(User, related_name="tool_call_approvals_to_decide")

    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)

    #: The approver who decided, or the person who cancelled. None for a request that is pending or expired.
    decided_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="tool_call_approvals_decided"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    #: Why it was decided so, e.g. the approver's note, ``cancelled``, ``expired``, or the error of a failed prompt.
    reason = models.TextField(blank=True, default="")

    #: When the request expires, and its call is denied.
    expires_at = models.DateTimeField()

    #: What continuing the prompt needs, as :class:`~smarter.apps.backoffice.llmtool.approvals.context.ApprovalRunContext`
    #: JSON: who pays for it, and what the session's client could display. It is cleared once the request is decided.
    run_context = models.JSONField(null=True, blank=True, default=None, encoder=json.SmarterJSONEncoder)

    #: The id of the chat's signed-in end user, encrypted, for the tools that need it, or None. It is cleared once the
    #: request is decided. See :class:`~smarter.apps.backoffice.llmtool.end_user.EndUser`.
    end_user_id = models.BinaryField(null=True, blank=True, default=None)

    def __str__(self) -> str:
        """Return the tool's name, and the request's status."""
        return f"{self.tool_name} ({self.status})"

    @property
    def is_pending(self) -> bool:
        """Return whether the request waits for a decision."""
        pending = self.status == self.Status.PENDING
        return pending

    def approver_names(self) -> list[str]:
        """
        Return the usernames of the request's approvers, sorted.

        :returns: The usernames.
        """
        usernames = sorted(user.username for user in self.approvers.all())
        return usernames

    def decided_by_name(self) -> Optional[str]:
        """
        Return the username of whoever decided the request.

        :returns: The username, or None.
        """
        if self.decided_by is None:
            return None
        return self.decided_by.username


__all__ = ["ToolCallApproval"]
