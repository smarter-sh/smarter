"""
Record a request for approval, and tell its approvers.

The harness doesn't write the request's row while the prompt runs: it queues a :class:`ToolCallApprovalRequest`
(:func:`~smarter.apps.backoffice.llmtool.tasks.queue.queue_record_tool_call_approval`), and a Celery worker saves it with
:func:`record_request`, then emails each approver a link to the web console's Approvals page
(:func:`notify_approvers`), where they decide. A request that is recorded already, e.g. by a retry, is left as it is.
"""

from datetime import datetime
from typing import Optional
from urllib.parse import urljoin

from django.db import transaction
from django.urls import reverse
from django.utils.html import escape
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.signals.approvals import (
    tool_call_approval_requested,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiToolConfirmation,
)
from smarter.apps.core.account.models import User
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .context import WAITS_FOR_APPROVER, ApprovalRunContext

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])

APPROVALS_PAGE_URL_NAME = "llmtool:tool_call_approvals_view"
"""The url name of the web console's Approvals page, which each approver's email links to."""


class ToolCallApprovalRequest(BaseModel):
    """A request for approval, as the harness queues it: the fields of a new :class:`ToolCallApproval` row."""

    model_config = ConfigDict(extra="forbid")

    prompt_id: int = Field(..., description="The chat session whose prompt waits.")
    account_id: int = Field(..., description="The account of the session's LLMClient.")
    tool_call_id: str = Field(..., description="The id of the LLM's tool call.")
    function_name: str = Field(..., description="The function that the LLM called.")
    tool_name: str = Field(..., description="The tool's name, as people know it.")
    resource_name: str = Field(default="", description="The name of the resource that offers the tool.")
    arguments: JsonValue = Field(default=None, description="The call's arguments, as the Guardrails left them.")
    requested_by_id: Optional[int] = Field(default=None, description="The signed-in user who was chatting, or null.")
    approver_ids: list[int] = Field(..., description="The users who may decide the request.")
    expires_at: datetime = Field(..., description="When the request expires.")
    run_context: ApprovalRunContext = Field(..., description="What finishing the prompt needs.")
    end_user_id: Optional[str] = Field(
        default=None, description="The chat's signed-in end user's id, encrypted, or null."
    )


def record_request(request: ToolCallApprovalRequest) -> Optional[ToolCallApproval]:
    """
    Save a request for approval, unless it is saved already.

    :param request: The request.
    :returns: The new row, or None if the session's request for the same tool call exists.
    """
    exists = ToolCallApproval.objects.filter(prompt_id=request.prompt_id, tool_call_id=request.tool_call_id).exists()
    if exists:
        logger.debug("the request for tool call %s is recorded already", request.tool_call_id)
        return None
    end_user_id = request.end_user_id.encode() if request.end_user_id else None
    with transaction.atomic():
        approval = ToolCallApproval.objects.create(
            prompt_id=request.prompt_id,
            account_id=request.account_id,
            tool_call_id=request.tool_call_id,
            function_name=request.function_name,
            tool_name=request.tool_name,
            resource_name=request.resource_name,
            arguments=request.arguments,
            requested_by_id=request.requested_by_id,
            expires_at=request.expires_at,
            run_context=request.run_context.model_dump(mode="json"),
            end_user_id=end_user_id,
        )
        approval.approvers.set(request.approver_ids)
    logger.info(
        "recorded request %s for approval of %s, for %s approvers",
        approval.pk,
        approval.tool_name,
        len(request.approver_ids),
    )
    tool_call_approval_requested.send(sender=record_request, approval=approval)
    return approval


def approvals_page_url() -> str:
    """
    Return the absolute url of the web console's Approvals page.

    :returns: The url, on the platform's own domain.
    """
    path = reverse(APPROVALS_PAGE_URL_NAME)
    url = urljoin(smarter_settings.environment_url, path)
    return url


def notification_body(approval: ToolCallApproval, url: str) -> str:
    """
    Return the HTML body of the email that asks an approver to decide a request.

    The tool's and the resource's names are escaped: an MCP server names its own tools, and may be hostile.

    :param approval: The request.
    :param url: The url of the Approvals page.
    :returns: The body.
    """
    tool_name = escape(approval.tool_name)
    resource = ""
    if approval.resource_name:
        resource = f" of {escape(approval.resource_name)}"
    expiry = approval.expires_at.strftime("%Y-%m-%d %H:%M %Z")
    body = (
        f"<p>A chat session asks to run <strong>{tool_name}</strong>{resource}, and waits for an approver.</p>"
        f'<p><a href="{url}">Review the request</a> before {expiry}.</p>'
    )
    return body


def pending_approval_of(prompt_id: int) -> Optional[ToolCallApproval]:
    """
    Return a chat session's request for approval that waits, if it has one.

    :param prompt_id: The session's id.
    :returns: The newest request that waits, or None.
    """
    approvals = ToolCallApproval.objects.filter(prompt_id=prompt_id, status=ToolCallApproval.Status.PENDING)
    approval = approvals.order_by("-created_at").first()
    return approval


def confirmation_of(approval: ToolCallApproval) -> PromptChatApiToolConfirmation:
    """
    Return the confirmation that tells a session's client that a request waits for an approver.

    :param approval: The request.
    :returns: The confirmation, whose ``waitsFor`` is ``approver``.
    """
    confirmation = PromptChatApiToolConfirmation(
        toolCallId=approval.tool_call_id,
        server=approval.resource_name or approval.tool_name,
        tool=approval.tool_name,
        arguments=approval.arguments,
        waitsFor=WAITS_FOR_APPROVER,
        expiresAt=approval.expires_at,
    )
    return confirmation


def notify_approvers(approval: ToolCallApproval) -> int:
    """
    Email each approver of a request a link to the web console's Approvals page.

    The email names the tool and its resource, never the call's arguments, which come from the user's conversation
    and are shown only to a signed-in approver. An approver without an email address is skipped.

    :param approval: The request.
    :returns: How many emails were sent.
    """
    url = approvals_page_url()
    # an MCP server names its own tools, so the name's line breaks, which an email header can't hold, become spaces.
    tool_name = " ".join(approval.tool_name.split())
    subject = f"Approval needed: {tool_name}"
    sent = 0
    approvers: list[User] = list(approval.approvers.all())
    for approver in approvers:
        if not approver.email:
            continue
        body = notification_body(approval, url)
        emailed = infrastructure.email.send_email(subject=subject, body=body, to=approver.email, html=True)
        if emailed:
            sent += 1
    logger.info("emailed %s approvers of request %s", sent, approval.pk)
    return sent


__all__ = [
    "APPROVALS_PAGE_URL_NAME",
    "ToolCallApprovalRequest",
    "approvals_page_url",
    "confirmation_of",
    "notification_body",
    "notify_approvers",
    "pending_approval_of",
    "record_request",
]
