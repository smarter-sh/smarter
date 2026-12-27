# pylint: disable=W0613
"""
Logs requests for approval of a tool call, and how each was decided.

A request is logged by its id and its tool's name, never with the call's arguments. The signals are in
:mod:`smarter.apps.backoffice.llmtool.signals.approvals`.
"""

from django.dispatch import receiver

from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.signals.approvals import (
    tool_call_approval_approved,
    tool_call_approval_denied,
    tool_call_approval_expired,
    tool_call_approval_failed,
    tool_call_approval_requested,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)

# A request's arguments and the approver's note come from people's conversations, so neither is logged: a request is
# named by its id and its tool.


@receiver(tool_call_approval_requested, dispatch_uid="tool_call_approval_requested")
def handle_tool_call_approval_requested(sender, approval: ToolCallApproval, **kwargs):
    """
    Log, at INFO, a request for approval of a tool call.

    :param sender: The function that sent the signal.
    :param approval: The request.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("request %s asks to approve %s, until %s", approval.pk, approval.tool_name, approval.expires_at)


@receiver(tool_call_approval_approved, dispatch_uid="tool_call_approval_approved")
def handle_tool_call_approval_approved(sender, approval: ToolCallApproval, **kwargs):
    """
    Log, at INFO, a tool call that an approver allowed.

    :param sender: The function that sent the signal.
    :param approval: The request.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("request %s: %s was approved", approval.pk, approval.tool_name)


@receiver(tool_call_approval_denied, dispatch_uid="tool_call_approval_denied")
def handle_tool_call_approval_denied(sender, approval: ToolCallApproval, **kwargs):
    """
    Log, at INFO, a tool call that an approver refused, or that its requester cancelled.

    :param sender: The function that sent the signal.
    :param approval: The request.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("request %s: %s was denied", approval.pk, approval.tool_name)


@receiver(tool_call_approval_expired, dispatch_uid="tool_call_approval_expired")
def handle_tool_call_approval_expired(sender, approval: ToolCallApproval, **kwargs):
    """
    Log, at INFO, a request for approval that nobody decided in time.

    :param sender: The function that sent the signal.
    :param approval: The request.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("request %s: %s expired undecided", approval.pk, approval.tool_name)


@receiver(tool_call_approval_failed, dispatch_uid="tool_call_approval_failed")
def handle_tool_call_approval_failed(sender, approval: ToolCallApproval, **kwargs):
    """
    Log, at WARNING, a decided request whose prompt failed to finish.

    :param sender: The function that sent the signal.
    :param approval: The request.
    :param kwargs: Other signal arguments, unused.
    """
    logger.warning("request %s: the prompt that waited for %s failed to finish", approval.pk, approval.tool_name)
