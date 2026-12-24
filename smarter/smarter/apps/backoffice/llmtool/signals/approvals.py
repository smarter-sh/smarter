"""Signals of tool calls that wait for an approver: a request for approval, and how it was decided."""

from django.dispatch import Signal

tool_call_approval_requested = Signal()
"""
Signal sent when a tool call's request for approval is recorded, and the prompt waits for an approver.

Arguments:
    approval (ToolCallApproval): The request.

Example::

    tool_call_approval_requested.send(sender=record_request, approval=approval)
"""

tool_call_approval_approved = Signal()
"""
Signal sent when an approver allows a tool call, before the prompt that waited for it continues.

Arguments:
    approval (ToolCallApproval): The request, decided.

Example::

    tool_call_approval_approved.send(sender=decide, approval=approval)
"""

tool_call_approval_denied = Signal()
"""
Signal sent when an approver refuses a tool call, or the person who asked cancels it.

Arguments:
    approval (ToolCallApproval): The request, decided. Its ``reason`` is the approver's note, or ``cancelled``.

Example::

    tool_call_approval_denied.send(sender=decide, approval=approval)
"""

tool_call_approval_expired = Signal()
"""
Signal sent when nobody decided a request for approval before it expired.

Arguments:
    approval (ToolCallApproval): The request, expired.

Example::

    tool_call_approval_expired.send(sender=decide, approval=approval)
"""

tool_call_approval_failed = Signal()
"""
Signal sent when the prompt of a decided request failed to finish.

The request's status is ``failed``.

Arguments:
    approval (ToolCallApproval): The request.

Example::

    tool_call_approval_failed.send(sender=mark_failed, approval=approval)
"""
