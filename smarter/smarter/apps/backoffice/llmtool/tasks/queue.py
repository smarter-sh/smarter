"""
The one place that queues the llmtool app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). So this module is where to look for what
queues a task, and the one place that a test patches so that nothing reaches a real worker. Celery Beat sends
``check_extension_updates`` and ``expire_tool_call_approvals`` by their names.
"""

from typing import Optional

from celery.result import AsyncResult
from django.db import transaction

from smarter.apps.backoffice.llmtool.approvals.requests import ToolCallApprovalRequest
from smarter.lib.typing import SmarterDictType

from .actions import post_action_slack_message, send_action_email
from .approvals import decide_tool_call_approval, record_tool_call_approval
from .plugins import create_plugin_selector_history
from .tool_calls import run_tool_call


def queue_create_plugin_selector_history(
    plugin_id: int,
    user_id: Optional[int],
    input_text: Optional[str],
    messages: Optional[list[SmarterDictType]],
    search_term: str,
) -> None:
    """
    Queue the record of why a plugin was selected.

    The task is :func:`~smarter.apps.backoffice.llmtool.tasks.plugins.create_plugin_selector_history`.

    The ``plugin_selected`` receiver calls it. It is a record, so there is nothing to check. It is queued once the
    current transaction commits.

    :param plugin_id: The plugin's id.
    :param user_id: The id of the user whose prompt selected it, if any.
    :param input_text: The text that selected it, if any.
    :param messages: The conversation that selected it, if there is no input text.
    :param search_term: The search term that matched.
    """
    kwargs = {
        "plugin_id": plugin_id,
        "user_id": user_id,
        "input_text": input_text,
        "messages": messages,
        "search_term": search_term,
    }
    transaction.on_commit(lambda: create_plugin_selector_history.delay(**kwargs))


def queue_run_tool_call(
    kind: str, call_token: str, label_json: Optional[str], queue_name: str, expires: float, call_id: str
) -> AsyncResult:
    """
    Send a tool call to the worker that runs its kind.

    The task is :func:`~smarter.apps.backoffice.llmtool.tasks.tool_calls.run_tool_call`.

    The tool runner (:mod:`smarter.apps.backoffice.llmtool.runner`) calls it, and waits for the result. Unlike every
    other queue function, it sends the task at once, not when the transaction commits: its caller waits for the result
    in the same request, so it can't wait for a commit that comes after it.

    :param kind: The call's ``kind``, e.g. ``http``.
    :param call_token: The call, as JSON, encrypted with its own key
        (:func:`~smarter.apps.backoffice.llmtool.runner.encryption.seal_call`).
    :param label_json: What the call is for, as JSON, or None.
    :param queue_name: The queue of the worker that runs the kind of call: the tool worker's, or the Extensions'.
    :param expires: Seconds after which a worker drops the call rather than run it, since nobody waits for it then.
    :param call_id: The call's id, under which the worker claims the call's key.
    :returns: The task's result, which the caller waits for.
    """
    args = (kind, call_token, label_json, call_id)
    async_result = run_tool_call.apply_async(args=args, queue=queue_name, expires=expires)
    return async_result


def queue_post_action_slack_message(llmclient_id: int, prompt_id: Optional[int], text: str) -> None:
    """
    Queue the Slack message of an LLM's action.

    The task is :func:`~smarter.apps.backoffice.llmtool.tasks.actions.post_action_slack_message`.

    An action tool calls it once the message's text has passed the LLMClient's Guardrails. The task reads the channel
    from the manifest itself, and checks that the platform still allows it. It is queued once the current transaction
    commits.

    :param llmclient_id: The LLMClient's id.
    :param prompt_id: The id of the prompt that took the action, or None.
    :param text: The text that the LLM wrote, screened.
    """
    kwargs = {
        "llmclient_id": llmclient_id,
        "prompt_id": prompt_id,
        "text": text,
    }
    transaction.on_commit(lambda: post_action_slack_message.delay(**kwargs))


def queue_record_tool_call_approval(request: ToolCallApprovalRequest) -> None:
    """
    Queue the record of a request for approval, and the emails to its approvers.

    The task is :func:`~smarter.apps.backoffice.llmtool.tasks.approvals.record_tool_call_approval`.

    The harness calls it when a tool call stops for an approver. The task's recording is idempotent, so there is nothing
    to check. It is queued once the current transaction commits.

    :param request: The request.
    """
    request_json = request.model_dump(mode="json")
    transaction.on_commit(lambda: record_tool_call_approval.delay(request=request_json))


def queue_decide_tool_call_approval(approval_id: int, status: str, decided_by_id: Optional[int], reason: str) -> None:
    """
    Queue the decision of a request for approval, after which its prompt continues.

    The task is :func:`~smarter.apps.backoffice.llmtool.tasks.approvals.decide_tool_call_approval`.

    An approver's decision and a cancel by the person chatting call it. The task acts only on a request that still
    waits, so a second decision does nothing. It is queued once the current transaction commits.

    :param approval_id: The request's id.
    :param status: ``approved`` or ``denied``.
    :param decided_by_id: The approver, or the person who cancelled the request.
    :param reason: The approver's note, or ``cancelled``.
    """
    kwargs = {
        "approval_id": approval_id,
        "status": status,
        "decided_by_id": decided_by_id,
        "reason": reason,
    }
    transaction.on_commit(lambda: decide_tool_call_approval.delay(**kwargs))


def queue_send_action_email(llmclient_id: int, prompt_id: Optional[int], subject: str, body: str) -> None:
    """
    Queue the email of an LLM's action.

    The task is :func:`~smarter.apps.backoffice.llmtool.tasks.actions.send_action_email`.

    An action tool calls it once the email's text has passed the LLMClient's Guardrails. The task reads the addresses
    from the manifest itself, so nothing here checks them. It is queued once the current transaction commits.

    :param llmclient_id: The LLMClient's id.
    :param prompt_id: The id of the prompt that took the action, or None.
    :param subject: The subject that the LLM wrote, screened.
    :param body: The text that the LLM wrote, screened.
    """
    kwargs = {
        "llmclient_id": llmclient_id,
        "prompt_id": prompt_id,
        "subject": subject,
        "body": body,
    }
    transaction.on_commit(lambda: send_action_email.delay(**kwargs))


__all__ = [
    "queue_create_plugin_selector_history",
    "queue_decide_tool_call_approval",
    "queue_post_action_slack_message",
    "queue_record_tool_call_approval",
    "queue_run_tool_call",
    "queue_send_action_email",
]
