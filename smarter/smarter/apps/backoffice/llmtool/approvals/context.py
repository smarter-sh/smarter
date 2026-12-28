"""
What a request for approval carries from the prompt that waits to the worker that finishes it.

A prompt that stops for an approver is finished later, in a Celery worker, without the http request that started it.
So the request records what the prompt needs to finish as it would have, in an :class:`ApprovalRunContext`: who pays
for it, the Smarter API key that authenticated it, and whether the session's client can display the LLM's questions.
The chat's signed-in end user, whom some tools need, is kept apart, encrypted, because their id is never stored in
the clear (see :class:`~smarter.apps.backoffice.llmtool.end_user.EndUser`).

When the worker finishes the prompt, it runs the harness inside :func:`approval_decision_context`, so that the harness
knows that the decision is an approver's, or the request's expiry, and not one that the person in the chat sent. Only
inside it may a call that waits for an approver run.
"""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

APPROVED = "approved"
"""The status of a request that an approver allowed: :attr:`ToolCallApproval.Status.APPROVED`."""

CANCELLED = "cancelled"
"""The reason of a request that the person in the chat cancelled."""

EXPIRED = "expired"
"""The reason, and the status, of a request that no approver decided in time."""

WAITS_FOR_APPROVER = "approver"
"""The ``waitsFor`` of a confirmation that an approver decides, not the person in the chat."""


class ApprovalRunContext(BaseModel):
    """What finishing a prompt that waits for an approver needs, besides its session: the ``run_context`` field."""

    model_config = ConfigDict(extra="forbid")

    prompting_user_profile_id: Optional[int] = Field(
        default=None, description="The profile of the person who prompted from the workbench, who pays, or null."
    )
    smarter_api_key_id: Optional[int] = Field(
        default=None, description="The Smarter API key that authenticated the prompt, which is charged too, or null."
    )
    end_user_key: str = Field(
        default="", description="The hash that stands for the chat's signed-in end user, or empty for anonymous."
    )
    shows_content_choices: bool = Field(
        default=False, description="Whether the session's client can display the LLM's questions with options."
    )
    prompt_tokens: Optional[int] = Field(
        default=None,
        description="The prompt tokens of the model call that chose the tool, which the call's charge uses.",
    )
    completion_tokens: Optional[int] = Field(
        default=None, description="The completion tokens of the model call that chose the tool."
    )
    total_tokens: Optional[int] = Field(
        default=None, description="The total tokens of the model call that chose the tool."
    )


@dataclass(frozen=True)
class ApprovalDecision:
    """
    The decision of a request for approval, as the worker that finishes its prompt hands it to the harness.

    :ivar tool_call_id: The id of the tool call that waits.
    :ivar status: ``approved``, ``denied`` or ``expired``.
    :ivar reason: The approver's note, :data:`CANCELLED`, or empty.
    :ivar prompt_tokens: The prompt tokens of the model call that chose the tool, or None if unknown. The call ran in
        an earlier request, so the worker's run of the tool charges them.
    :ivar completion_tokens: That model call's completion tokens, or None.
    :ivar total_tokens: That model call's total tokens, or None.
    """

    tool_call_id: str
    status: str
    reason: str = ""
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None

    @property
    def allows(self) -> bool:
        """Return whether the call runs."""
        allows = self.status == APPROVED
        return allows


_decision: ContextVar[Optional[ApprovalDecision]] = ContextVar("smarter_llmtool_approval_decision", default=None)
"""The decision that the worker is finishing a prompt with, set by :func:`approval_decision_context`."""


@contextlib.contextmanager
def approval_decision_context(decision: ApprovalDecision) -> Generator[None]:
    """
    Finish a prompt, for the length of the block, with the decision of its request for approval.

    **Example usage**::

        with approval_decision_context(ApprovalDecision(tool_call_id, "approved")):
            response = handler(user_profile, prompt, data)

    :param decision: The decision.
    :yields: Nothing.
    """
    token = _decision.set(decision)
    try:
        yield
    finally:
        _decision.reset(token)


def current_approval_decision() -> Optional[ApprovalDecision]:
    """
    Return the decision that the worker is finishing a prompt with.

    :returns: The decision, or None in any other prompt, e.g. one that the person in the chat sent.
    """
    decision = _decision.get()
    return decision


__all__ = [
    "APPROVED",
    "CANCELLED",
    "EXPIRED",
    "ApprovalDecision",
    "ApprovalRunContext",
    "approval_decision_context",
    "current_approval_decision",
]
