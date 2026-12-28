"""
Celery tasks for tool call approvals: record a request, decide one, and expire those that waited too long.

A prompt whose tool call needs an approver stops and queues :func:`record_tool_call_approval`, which
writes the request and emails its approvers. An approver's decision, or a cancel by the person
chatting, queues :func:`decide_tool_call_approval`, which runs or denies the call and continues the
prompt. Celery Beat sends :func:`expire_tool_call_approvals`, which denies each request that has
waited past its ``expires_at``.

Each is queued by a function of :mod:`smarter.apps.backoffice.llmtool.tasks.queue`, never with ``.delay()`` or
``.apply_async()`` (ADR-030, rule 10), or sent by Celery Beat. See
:mod:`smarter.apps.backoffice.llmtool.approvals`.
"""

from typing import Optional

from django.utils import timezone

from smarter.apps.backoffice.llmtool.approvals.context import EXPIRED
from smarter.apps.backoffice.llmtool.approvals.decisions import decide
from smarter.apps.backoffice.llmtool.approvals.requests import (
    ToolCallApprovalRequest,
    notify_approvers,
    record_request,
)
from smarter.apps.backoffice.llmtool.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.record_tool_call_approval", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def record_tool_call_approval(request: SmarterDictType) -> Optional[int]:
    """
    Record a request for approval of a tool call, and email its approvers.

    Recording is idempotent: a retried task finds the row it wrote and sends no second email.

    :param request: The request, a :class:`~smarter.apps.backoffice.llmtool.approvals.requests.ToolCallApprovalRequest`
        as JSON.
    :returns: The request's id, or None if it was recorded already.
    """
    approval_request = ToolCallApprovalRequest.model_validate(request)
    approval = record_request(approval_request)
    if approval is None:
        logger.debug("request for approval of %s is recorded already", approval_request.tool_name)
        return None
    notified = notify_approvers(approval)
    logger.info("request %s for approval of %s sent to %s approvers", approval.pk, approval.tool_name, notified)
    return approval.pk


@app.task(
    name=f"{TASK_NAME_PREFIX}.decide_tool_call_approval", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def decide_tool_call_approval(approval_id: int, status: str, decided_by_id: Optional[int], reason: str) -> bool:
    """
    Decide a request for approval of a tool call, and continue the prompt that waits for it.

    :param approval_id: The request's id.
    :param status: ``approved`` or ``denied``.
    :param decided_by_id: The approver, or the person who cancelled the request.
    :param reason: The approver's note, or ``cancelled``.
    :returns: True if this task decided it, False if it was decided already.
    """
    decided = decide(approval_id, status, decided_by_id, reason)
    return decided


@app.task(
    name=f"{TASK_NAME_PREFIX}.expire_tool_call_approvals", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def expire_tool_call_approvals() -> list[int]:
    """
    Deny every request for approval that has waited past its ``expires_at``.

    Celery Beat sends it. Each expiry goes through the same decision as an approver's, so the prompt
    that waits is answered with a denial, and its journal entry records the expiry.

    :returns: The ids of the requests that this run expired.
    """
    now = timezone.now()
    overdue = ToolCallApproval.objects.filter(status=ToolCallApproval.Status.PENDING, expires_at__lte=now)
    overdue_ids = list(overdue.values_list("pk", flat=True))
    expired = []
    for approval_id in overdue_ids:
        decided = decide(approval_id, ToolCallApproval.Status.EXPIRED, None, EXPIRED)
        if decided:
            expired.append(approval_id)
    if expired:
        logger.info("expired %s requests for approval", len(expired))
    return expired
