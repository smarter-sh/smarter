"""
Which tool calls wait for an approver, who the approvers are, and what the LLM reads when a call doesn't run.

The resource that offers a tool may require an approver for its calls, e.g. an MCPClient's ``requireApproval``, and
the LLMClient may add any tool by name, in its manifest's ``spec.config.approval.tools``
(:func:`llmclient_requires_approval`). Either way, the LLMClient's own settings say who decides: the users that they
name, or else the admins of the LLMClient's account, never the person who is chatting (:func:`approvers_for`), and how
long the request waits (:func:`expires_at`).
"""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Optional

from django.db.models import Q
from django.utils import timezone

from smarter.apps.backoffice.mcpclient.connection import matches_any
from smarter.apps.core.account.models import User, UserProfile

from .context import CANCELLED, EXPIRED, ApprovalDecision

if TYPE_CHECKING:
    from smarter.apps.frontoffice.llmclient.models import LLMClient


def llmclient_requires_approval(llmclient: "LLMClient", tool_name: str) -> bool:
    """
    Return whether an LLMClient's manifest requires an approver for every call of a tool.

    :param llmclient: The LLMClient.
    :param tool_name: The tool's name, as people know it, e.g. a plugin's name, or an MCP server's tool's.
    :returns: True if a pattern of ``spec.config.approval.tools`` matches it.
    """
    settings = llmclient.approval_settings()
    matches = matches_any(tool_name, settings.tools)
    return matches


def approvers_for(llmclient: "LLMClient", requested_by: Optional[User]) -> list[User]:
    """
    Return the users who may decide a request for approval of one of an LLMClient's tool calls.

    They are the active users of the LLMClient's account whom its manifest's ``spec.config.approval.approvers`` names,
    or else its admins, by ``UserProfile.is_account_admin`` or ``User.is_staff``, as
    :meth:`~smarter.apps.core.account.models.user_profile.lookups.UserProfileLookups.admin_for_account` finds them,
    except the person whose prompt made the request.

    :param llmclient: The LLMClient.
    :param requested_by: The signed-in user who was chatting, or None for an anonymous visitor.
    :returns: The approvers, by username. Empty when nobody may decide, and the call can't wait.
    """
    settings = llmclient.approval_settings()
    account = llmclient.user_profile.account
    profiles = UserProfile.objects.filter(account=account, user__is_active=True).select_related("user")
    if settings.approvers:
        profiles = profiles.filter(user__username__in=settings.approvers)
    else:
        is_admin = Q(is_account_admin=True) | Q(user__is_staff=True)
        profiles = profiles.filter(is_admin)
    approvers: list[User] = []
    for profile in profiles.order_by("user__username"):
        user = profile.user
        is_requester = requested_by is not None and user.pk == requested_by.pk
        if is_requester:
            continue
        approvers.append(user)
    return approvers


def expires_at(llmclient: "LLMClient", now: Optional[datetime] = None) -> datetime:
    """
    Return when a request for approval that an LLMClient's prompt makes now expires.

    :param llmclient: The LLMClient.
    :param now: The time of the request, by default now.
    :returns: The time, ``spec.config.approval.expiresAfterHours`` later.
    """
    settings = llmclient.approval_settings()
    start = now or timezone.now()
    expiry = start + timedelta(hours=settings.expiresAfterHours)
    return expiry


def no_approver_text(tool_name: str) -> str:
    """
    Return the tool message that tells the LLM that a call didn't run, because nobody may approve it.

    :param tool_name: The tool's name.
    :returns: The text.
    """
    text = (
        f"This call of {tool_name} needs an approver's permission, and nobody may give it, so it did not run. "
        "Tell the user that it can't be done here."
    )
    return text


def denied_text(tool_name: str, decision: ApprovalDecision) -> str:
    """
    Return the tool message that tells the LLM why a call that waited for an approver didn't run.

    :param tool_name: The tool's name.
    :param decision: The request's decision: denied by an approver, cancelled by the user, or expired.
    :returns: The text, with the approver's note, if they wrote one.
    """
    if decision.status == EXPIRED:
        text = f"No approver decided on this call of {tool_name} in time, so it did not run."
        return text
    if decision.reason == CANCELLED:
        text = f"The user cancelled this call of {tool_name} while it waited for an approver, so it did not run."
        return text
    text = f"An approver denied this call of {tool_name}, so it did not run. Don't call it again unless the user asks."
    if decision.reason:
        text = f"{text} The approver's note: {decision.reason}"
    return text


__all__ = [
    "approvers_for",
    "denied_text",
    "expires_at",
    "llmclient_requires_approval",
    "no_approver_text",
]
