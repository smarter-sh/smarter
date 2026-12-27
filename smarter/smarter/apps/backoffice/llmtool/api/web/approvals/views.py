# pylint: disable=W0613
"""
Views of the web console's Approvals page api: the requests that the signed-in user may decide, and their decisions.

``listview/`` returns the requests for approval of which the signed-in user is an approver, newest first, as a
:class:`~smarter.apps.backoffice.llmtool.approvals.contract.ToolCallApprovalPage`. ``decide/<approval_id>/`` takes an
approver's :class:`~smarter.apps.backoffice.llmtool.approvals.contract.ToolCallApprovalDecisionRequest` and queues the
decision, which a worker makes: it runs the call or denies it, and finishes the prompt that waits. A user who isn't one
of the request's approvers gets a 404, as for a request that doesn't exist, so that nobody learns of another's requests.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.llmtool.approvals.contract import (
    ToolCallApprovalDecisionRequest,
    ToolCallApprovalDecisionResponse,
    ToolCallApprovalItem,
    ToolCallApprovalPage,
)
from smarter.apps.backoffice.llmtool.approvals.decisions import decider
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.tasks.queue import queue_decide_tool_call_approval
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.apps.core.account.views.base import SmarterAuthenticatedWebView
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])

MAXIMUM_LISTED = 200
"""The most requests that the list returns: the newest."""


def approvals_of(user: User):
    """
    Return the requests of which a user is an approver, newest first, with what their items read.

    :param user: The user.
    :returns: The requests' queryset.
    """
    approvals = ToolCallApproval.objects.filter(approvers=user)
    approvals = approvals.select_related("prompt__llmclient", "requested_by", "decided_by")
    approvals = approvals.order_by("-created_at")
    return approvals


class ToolCallApprovalListApiView(SmarterAuthenticatedWebView):
    """
    The requests for approval that the signed-in user may decide, or decided.

    The console calls it with ``POST /api/web/llmtool/approvals/listview/``.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the user's requests for approval, newest first.

        :param request: The request.
        :returns: A :class:`ToolCallApprovalPage`, as JSON; ``401`` if not signed in.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User):
            return JsonResponse({"error": "Not signed in."}, status=HTTPStatus.UNAUTHORIZED)
        approvals = approvals_of(user)[:MAXIMUM_LISTED]
        items = []
        for approval in approvals:
            # every listed request names the user as an approver, so they may decide each one that waits.
            item = ToolCallApprovalItem.from_model(approval, can_decide=approval.is_pending)
            items.append(item)
        page = ToolCallApprovalPage(objects=items)
        return JsonResponse(page.to_json(), status=HTTPStatus.OK)


class ToolCallApprovalDecideApiView(SmarterAuthenticatedWebView):
    """An approver's decision of a request: ``POST /api/web/llmtool/approvals/decide/<approval_id>/``."""

    def post(self, request: HttpRequest, *args, approval_id: int = 0, **kwargs) -> JsonResponse:
        """
        Queue an approver's decision of a request that waits.

        :param request: The request, whose body is a :class:`ToolCallApprovalDecisionRequest`, as JSON.
        :param approval_id: The request's id.
        :returns: A :class:`ToolCallApprovalDecisionResponse`, as JSON, with status ``202``; ``400`` for an invalid
            body; ``401`` if not signed in; ``404`` for a request of which the user is not an approver; ``409`` for a
            request that no longer waits.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User):
            return JsonResponse({"error": "Not signed in."}, status=HTTPStatus.UNAUTHORIZED)
        try:
            body = ToolCallApprovalDecisionRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid decision of request %s by user %s: %s", approval_id, user.pk, type(e).__name__)
            return JsonResponse({"error": "Invalid request body."}, status=HTTPStatus.BAD_REQUEST)
        approval = approvals_of(user).filter(pk=approval_id).first()
        if approval is None:
            return JsonResponse({"error": "Not found."}, status=HTTPStatus.NOT_FOUND)
        if not decider(user, approval):
            return JsonResponse({"error": "The request no longer waits."}, status=HTTPStatus.CONFLICT)
        if body.decision == "approve":
            status = ToolCallApproval.Status.APPROVED
        else:
            status = ToolCallApproval.Status.DENIED
        queue_decide_tool_call_approval(approval.pk, status, user.pk, body.reason)
        logger.info("user %s decided request %s for approval: %s", user.pk, approval.pk, status)
        item = ToolCallApprovalItem.from_model(approval, can_decide=False)
        response = ToolCallApprovalDecisionResponse(approval=item)
        return JsonResponse(response.to_json(), status=HTTPStatus.ACCEPTED)


__all__ = ["MAXIMUM_LISTED", "ToolCallApprovalDecideApiView", "ToolCallApprovalListApiView", "approvals_of"]
