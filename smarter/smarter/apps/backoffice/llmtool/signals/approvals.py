"""
The signals of requests for approval of a tool call, and of how each was decided.

The request is a :class:`~smarter.apps.backoffice.llmtool.models.ToolCallApproval`, which each signal carries.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.approvals` log them.
"""

from django.dispatch import Signal

tool_call_approval_requested = Signal()
"""
Sent when a tool call's request for approval is recorded, and the prompt waits for an approver.

:param approval: The request.

.. code-block:: python

    tool_call_approval_requested.send(sender=record_request, approval=approval)
"""

tool_call_approval_approved = Signal()
"""
Sent when an approver allows a tool call, before the prompt that waited for it continues.

:param approval: The request, decided.

.. code-block:: python

    tool_call_approval_approved.send(sender=decide, approval=approval)
"""

tool_call_approval_denied = Signal()
"""
Sent when an approver refuses a tool call, or the person who asked cancels it.

:param approval: The request, decided. Its ``reason`` is the approver's note, or ``cancelled``.

.. code-block:: python

    tool_call_approval_denied.send(sender=decide, approval=approval)
"""

tool_call_approval_expired = Signal()
"""
Sent when nobody decided a request for approval before it expired.

:param approval: The request, expired.

.. code-block:: python

    tool_call_approval_expired.send(sender=decide, approval=approval)
"""

tool_call_approval_failed = Signal()
"""
Sent when the prompt of a decided request failed to finish.

The request's status is ``failed``.

:param approval: The request.

.. code-block:: python

    tool_call_approval_failed.send(sender=mark_failed, approval=approval)
"""
