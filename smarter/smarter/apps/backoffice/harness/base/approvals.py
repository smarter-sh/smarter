"""
Stop a prompt before a tool call that an approver must allow, and let the decision finish it later.

A tool's resource may require an approver for its calls, e.g. an MCPClient's ``requireApproval``, and the LLMClient may
add any tool, in its manifest's ``spec.config.approval.tools`` (see :mod:`smarter.apps.backoffice.llmtool.approvals`).
When the LLM calls one, :meth:`ApprovalsMixin.pause_for_approval` stops the prompt with the call unanswered, as a
confirmation does, and queues the request for approval, which a Celery worker records and emails to the approvers.
The prompt's response carries the call in its ``confirmation``, whose ``waitsFor`` is ``approver``.

The person in the chat can't allow the call. While it waits, each prompt of the session is answered with a note that it
waits, and changes nothing, unless it denies the call, which cancels the request
(:meth:`~smarter.apps.backoffice.harness.lifecycle.llm_requests.LLMRequestsMixin.answer_while_approval_waits`). The
decision, the approver's, the person's cancellation or the request's expiry, finishes the prompt in the worker, inside
:func:`~smarter.apps.backoffice.llmtool.approvals.context.approval_decision_context`, which alone lets the call run.
"""

from typing import Optional

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
)
from pydantic import JsonValue

from smarter.apps.backoffice.llmtool.approvals.approvers import (
    approvers_for,
    expires_at,
    llmclient_requires_approval,
    no_approver_text,
)
from smarter.apps.backoffice.llmtool.approvals.context import (
    WAITS_FOR_APPROVER,
    ApprovalRunContext,
    current_approval_decision,
)
from smarter.apps.backoffice.llmtool.approvals.requests import (
    ToolCallApprovalRequest,
    confirmation_of,
    pending_approval_of,
)
from smarter.apps.backoffice.llmtool.end_user import current_end_user
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.tasks.queue import queue_record_tool_call_approval
from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.backoffice.mcpserver.services.acting_user import current_acting_user
from smarter.apps.backoffice.prompt.content_choices import content_choices_shown
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiToolConfirmation,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    tool_result_message,
)
from smarter.apps.core.secret.models import Secret
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType, required

from .const import should_log
from .content_choices import ContentChoicesMixin

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class ApprovalsMixin(ContentChoicesMixin):
    """
    Stop a prompt before a tool call that an approver must allow.

    See the module's docstring.
    """

    def tool_waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call of a function before it runs.

        The function's toolkit says first (:meth:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit.waits_for`). The
        LLMClient's ``spec.config.approval.tools`` then adds the tools of any resource, by name. The chat's own tools,
        e.g. a cart's, which no resource offers, never wait for an approver.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: Nobody, the person in the chat, or an approver.
        """
        dispatcher = self.tool_dispatcher()
        waits_for = dispatcher.waits_for(function_name, arguments)
        if waits_for == ToolWait.APPROVER:
            return waits_for
        resource_name = dispatcher.resource_name(function_name)
        if resource_name is None:
            return waits_for
        llmclient = getattr(self.prompt, "llmclient", None)
        if llmclient is None:
            return waits_for
        tool_name = dispatcher.display_name(function_name)
        if llmclient_requires_approval(llmclient, tool_name):
            return ToolWait.APPROVER
        return waits_for

    def pause_for_approval(self, tool_call: ChatCompletionMessageToolCall) -> bool:
        """
        Stop the prompt before a tool call, and queue the request for an approver to allow or deny it.

        A call that nobody may approve doesn't wait: the LLM is told that it didn't run.

        :param tool_call: The call, as the Guardrails left it.
        :returns: True if the prompt stopped, False if the call was answered at once.
        """
        function_name = tool_call.function.name
        dispatcher = self.tool_dispatcher()
        tool_name = dispatcher.display_name(function_name)
        resource_name = dispatcher.resource_name(function_name) or tool_name
        prompt = required(self.prompt, "prompt")
        llmclient = getattr(prompt, "llmclient", None)
        requested_by = current_acting_user()
        approvers = approvers_for(llmclient, requested_by) if llmclient is not None else []
        if llmclient is None or not approvers:
            logger.warning("nobody may approve %s of %s, so the call didn't run", tool_name, resource_name)
            text = no_approver_text(tool_name)
            self.append_message(tool_result_message(text, tool_call_id=tool_call.id, name=function_name))
            # the answer depends on who may approve, which the LLMClient's account may change at any time.
            self.prompt_cacheable = False
            return False
        try:
            arguments: JsonValue = json.loads(tool_call.function.arguments or "{}")
        except json.JSONDecodeError:
            # the approver sees the arguments as the LLM wrote them.
            arguments = tool_call.function.arguments
        expiry = expires_at(llmclient)
        end_user = current_end_user()
        prompting_user_profile = self.prompting_user_profile
        smarter_api_key = self.smarter_api_key
        run_context = ApprovalRunContext(
            prompting_user_profile_id=prompting_user_profile.pk if prompting_user_profile is not None else None,
            smarter_api_key_id=smarter_api_key.pk if smarter_api_key is not None else None,
            end_user_key=end_user.key if end_user is not None else "",
            shows_content_choices=content_choices_shown(),
            # the model call that chose the tool is charged now; the tool's own charge, once it runs, uses its tokens.
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            total_tokens=self.total_tokens,
        )
        # the end user's id is never stored in the clear.
        end_user_id = Secret.encrypt(end_user.user_id).decode() if end_user is not None else None
        request = ToolCallApprovalRequest(
            prompt_id=prompt.pk,
            account_id=llmclient.user_profile.account_id,  # type: ignore[attr-defined]
            tool_call_id=tool_call.id,
            function_name=function_name,
            tool_name=tool_name,
            resource_name=resource_name,
            arguments=arguments,
            requested_by_id=requested_by.pk if requested_by is not None else None,
            approver_ids=[approver.pk for approver in approvers],
            expires_at=expiry,
            run_context=run_context,
            end_user_id=end_user_id,
        )
        queue_record_tool_call_approval(request)
        self.confirmation = PromptChatApiToolConfirmation(
            toolCallId=tool_call.id,
            server=resource_name,
            tool=tool_name,
            arguments=arguments,
            waitsFor=WAITS_FOR_APPROVER,
            expiresAt=expiry,
        )
        # an answer that waits for an approver is never cached.
        self.prompt_cacheable = False
        self.append_note(
            f"Waiting for an approver to allow {tool_name} of {resource_name} to run. "
            "You may cancel the request, which denies it."
        )
        logger.info("prompt %s waits for an approver to allow %s of %s", prompt.pk, tool_name, resource_name)
        return True

    def pending_approval(self) -> Optional[ToolCallApproval]:
        """
        Return the session's request for approval that still waits, if there is one.

        A worker that is finishing the prompt with the approver's decision gets None, since nothing waits any more.

        :returns: The request, or None.
        """
        if current_approval_decision() is not None:
            return None
        if self.prompt is None or self.prompt.pk is None:
            return None
        approval = pending_approval_of(self.prompt.pk)
        return approval

    def approval_confirmation(self, approval: ToolCallApproval) -> PromptChatApiToolConfirmation:
        """
        Return the confirmation that tells the session's client that a request waits for an approver.

        :param approval: The request.
        :returns: The confirmation.
        """
        confirmation = confirmation_of(approval)
        return confirmation


__all__ = ["ApprovalsMixin"]
