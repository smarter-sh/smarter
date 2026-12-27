"""
Decide a request for approval, and finish the prompt that waits for it.

Every decision goes through :func:`decide`, in a Celery worker: an approver's (allow or deny, in the web console), the
person's in the chat (cancel, which denies), and the request's expiry (which Celery Beat finds, and which denies). So
one place changes a request's status, once: a request that is decided already, e.g. by an approver a moment earlier,
is left as it is.

Then :func:`finish_prompt` sends the session's next prompt, as the person's own client would, with the decision: the
harness runs the call, exactly as the request recorded it, or tells the LLM why it didn't run, and the LLM answers.
The prompt is charged as the one that waited would have been. Its answer joins the session's history, where the chat
finds it. The journal gets one entry: who decided what, when, and the prompt's result.
"""

from dataclasses import replace
from http import HTTPStatus
from typing import Optional

from django.db import transaction
from django.dispatch import Signal
from django.utils import timezone

from smarter.apps.backoffice.llmtool.end_user import EndUser
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.signals.approvals import (
    tool_call_approval_approved,
    tool_call_approval_denied,
    tool_call_approval_expired,
    tool_call_approval_failed,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import (
    journal_context,
    journal_is_enabled,
    new_journal_key,
)
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.tasks.entries import (
    SAMJournalEntryRecord,
    report_lost_entry,
)
from smarter.apps.core.journal.tasks.queue import queue_journal_entry
from smarter.apps.core.secret.models import Secret
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .context import (
    APPROVED,
    ApprovalDecision,
    ApprovalRunContext,
    approval_decision_context,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])
error_logger = logging.getSmarterLogger(__name__)
"""Logs whatever the waffle switches: a prompt that failed to finish."""

DECIDED_SIGNALS: dict[str, Signal] = {
    ToolCallApproval.Status.APPROVED: tool_call_approval_approved,
    ToolCallApproval.Status.DENIED: tool_call_approval_denied,
    ToolCallApproval.Status.EXPIRED: tool_call_approval_expired,
}
"""The signal that :func:`decide` sends for each decision, by the request's status."""


def claim(approval_id: int, status: str, decided_by_id: Optional[int], reason: str) -> Optional[ToolCallApproval]:
    """
    Record a request's decision, if nothing decided it first.

    :param approval_id: The request's id.
    :param status: ``approved``, ``denied`` or ``expired``.
    :param decided_by_id: The approver, or the person who cancelled, or None for an expiry.
    :param reason: The approver's note, ``cancelled``, ``expired``, or empty.
    :returns: The request, decided, or None if it doesn't exist or was decided already.
    """
    with transaction.atomic():
        approval = ToolCallApproval.objects.select_for_update().filter(pk=approval_id).first()
        if approval is None:
            logger.warning("request %s for approval doesn't exist", approval_id)
            return None
        if not approval.is_pending:
            logger.info("request %s was decided already: %s", approval_id, approval.status)
            return None
        approval.status = status
        approval.decided_by_id = decided_by_id  # type: ignore[attr-defined]
        approval.decided_at = timezone.now()
        approval.reason = reason
        approval.save(update_fields=["status", "decided_by", "decided_at", "reason", "updated_at"])
    return approval


def decrypted_end_user(approval: ToolCallApproval, run_context: ApprovalRunContext) -> Optional[EndUser]:
    """
    Return the chat's signed-in end user, whose id the request kept encrypted.

    :param approval: The request.
    :param run_context: Its run context, with the user's key.
    :returns: The user, or None for an anonymous session.
    """
    if not approval.end_user_id or not run_context.end_user_key:
        return None
    token = bytes(approval.end_user_id)
    user_id = Secret.get_fernet().decrypt(token).decode()
    end_user = EndUser(user_id=user_id, key=run_context.end_user_key)
    return end_user


def finish_prompt(approval: ToolCallApproval, decision: ApprovalDecision) -> SmarterDictType:
    """
    Send the session's next prompt with the request's decision, and return its response.

    It runs as the person's own prompt would: as the LLMClient's owner, charged to whoever the request recorded, with
    the chat's signed-in end user, and inside :func:`~.context.approval_decision_context`, so that the harness may run
    the call. See :func:`smarter.apps.frontoffice.llmclient.prompting.in_process.send_decision`.

    :param approval: The request, decided.
    :param decision: Its decision.
    :returns: The harness's response, as the chat api's view receives it.
    """
    # imported here: the llmclient app's prompting imports the harness, which imports this app.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.llmclient.prompting.in_process import send_decision

    run_context = ApprovalRunContext.model_validate(approval.run_context or {})
    prompting_user_profile = None
    if run_context.prompting_user_profile_id is not None:
        prompting_user_profile = UserProfile.objects.filter(pk=run_context.prompting_user_profile_id).first()
    smarter_api_key = None
    if run_context.smarter_api_key_id is not None:
        smarter_api_key = SmarterAuthToken.objects.filter(pk=run_context.smarter_api_key_id).first()
    end_user = decrypted_end_user(approval, run_context)
    # the tool's charge uses the tokens of the model call that chose it, which ran in the request that waited.
    decision = replace(
        decision,
        prompt_tokens=run_context.prompt_tokens,
        completion_tokens=run_context.completion_tokens,
        total_tokens=run_context.total_tokens,
    )
    with approval_decision_context(decision):
        response = send_decision(
            session=approval.prompt,
            decision=decision,
            acting=approval.requested_by,
            end_user=end_user,
            shows_content_choices=run_context.shows_content_choices,
            prompting_user_profile=prompting_user_profile,
            smarter_api_key=smarter_api_key,
        )
    return response


def journal_decision(approval: ToolCallApproval, response: SmarterDictType, journal_key: Optional[str]) -> None:
    """
    Queue the journal entry of a request's end: who decided what, when, and the prompt's result.

    :param approval: The request, decided.
    :param response: The response of the prompt that the decision finished.
    :param journal_key: The key that the prompt's charges carry, or None to choose one.
    """
    if not journal_is_enabled():
        return
    command = SmarterJournalCliCommands.APPROVE if approval.status == APPROVED else SmarterJournalCliCommands.REJECT
    llmclient = approval.prompt.llmclient
    request: SmarterDictType = {
        "approval": approval.pk,
        "session": approval.prompt.pk,
        "toolCallId": approval.tool_call_id,
        "tool": approval.tool_name,
        "resource": approval.resource_name,
        "arguments": approval.arguments,
        "requestedBy": approval.requested_by.username if approval.requested_by else None,
        "requestedAt": approval.created_at.isoformat() if approval.created_at else None,
        "status": approval.status,
        "decidedBy": approval.decided_by_name(),
        "decidedAt": approval.decided_at.isoformat() if approval.decided_at else None,
        "reason": approval.reason,
    }
    status_code = response.get("statusCode", HTTPStatus.OK.value)
    record = SAMJournalEntryRecord(
        key=journal_key or new_journal_key(),
        created_at=timezone.now(),
        user_id=approval.decided_by_id,  # type: ignore[attr-defined]
        thing=SmarterJournalThings.LLM_CLIENT.value,
        command=command.value,
        status_code=status_code if isinstance(status_code, int) else HTTPStatus.OK.value,
        request=request,
        response=response,
        resource_locator=llmclient.record_locator if llmclient else "",
    )
    try:
        queue_journal_entry(record)
    # the decision is made, and the prompt is finished, whether or not they could be journaled.
    except Exception as e:  # pylint: disable=broad-exception-caught
        report_lost_entry(record, e)


def forget_run_context(approval: ToolCallApproval) -> None:
    """
    Clear what the request kept to finish its prompt, the end user's encrypted id included.

    :param approval: The request, decided.
    """
    approval.run_context = None
    approval.end_user_id = None
    approval.save(update_fields=["run_context", "end_user_id", "updated_at"])


def mark_failed(approval: ToolCallApproval) -> None:
    """
    Record that a request's prompt failed to finish: its status is ``failed``.

    The approver's note stays as they wrote it. The error is in the log, by its class.

    :param approval: The request.
    """
    approval.status = ToolCallApproval.Status.FAILED
    approval.save(update_fields=["status", "updated_at"])
    tool_call_approval_failed.send(sender=mark_failed, approval=approval)


def decide(approval_id: int, status: str, decided_by_id: Optional[int] = None, reason: str = "") -> bool:
    """
    Decide a request for approval, and finish the prompt that waits for it.

    :param approval_id: The request's id.
    :param status: ``approved``, ``denied`` or ``expired``.
    :param decided_by_id: The approver, or the person who cancelled, or None for an expiry.
    :param reason: The approver's note, ``cancelled``, ``expired``, or empty.
    :returns: True if this call decided it, False if it was decided already, or doesn't exist.
    """
    approval = claim(approval_id, status, decided_by_id, reason)
    if approval is None:
        return False
    decided_signal = DECIDED_SIGNALS.get(approval.status)
    if decided_signal is not None:
        decided_signal.send(sender=decide, approval=approval)
    decision = ApprovalDecision(tool_call_id=approval.tool_call_id, status=status, reason=reason)
    llmclient = approval.prompt.llmclient
    locator = llmclient.record_locator if llmclient else ""
    # pylint: disable=broad-exception-caught
    try:
        with journal_context(locator) as journal_key:
            response = finish_prompt(approval, decision)
            journal_decision(approval, response, journal_key)
    except Exception as e:
        error_logger.error(
            "the prompt of request %s for approval failed to finish: %s",
            approval.pk,
            type(e).__name__,
        )
        mark_failed(approval)
        return True
    finally:
        forget_run_context(approval)
    logger.info("request %s for approval of %s is %s", approval.pk, approval.tool_name, approval.status)
    return True


def decider(user: User, approval: ToolCallApproval) -> bool:
    """
    Return whether a user may allow or deny a request: one of its approvers, while it waits.

    :param user: The user.
    :param approval: The request.
    :returns: True if they may.
    """
    if not approval.is_pending:
        return False
    is_approver = approval.approvers.filter(pk=user.pk).exists()
    return is_approver


__all__ = [
    "DECIDED_SIGNALS",
    "claim",
    "decide",
    "decider",
    "decrypted_end_user",
    "finish_prompt",
    "forget_run_context",
    "journal_decision",
    "mark_failed",
]
