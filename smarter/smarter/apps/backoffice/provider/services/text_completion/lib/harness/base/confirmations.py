"""
Ask the user to allow or deny a tool call before it runs.

The toolkit that offers a tool says whether its calls wait for the user
(:meth:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit.waits_for`), e.g. an MCPClient's
``requireConfirmation`` patterns and its ``confirmDestructive`` flag (see
:func:`smarter.apps.backoffice.mcpclient.toolkit.needs_confirmation`). When the LLM calls one, the harness answers the
calls before it, then pauses: the prompt's response carries the call in its ``confirmation``, and the conversation's
thread is saved with the call unanswered.

The session's next prompt answers it. A prompt with a ``confirmation`` decision (see
:class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiToolDecision`) runs the call, or tells
the LLM that the user declined it, then answers the round's other calls, which may pause again,
and continues the prompt. A prompt with a new message instead declines every call that waits, so
that each tool call of the thread keeps its answer.

The state is the thread itself, which the server stores. No table records a pause, and whoever can
send the session's next prompt may answer it. The request, decision included, is journaled with
the prompt.

Before a call can wait, the LLMClient's ``arguments`` Guardrails screen it
(:meth:`ConfirmationsMixin.screen_tool_call`), so that the user is never asked to allow a call that a
Guardrail blocks, and sees a redacted call's arguments as they will be sent.

A call may wait for one of the LLMClient's approvers instead of the user
(:class:`~.approvals.ApprovalsMixin`). It pauses the same way, but only the approver's decision, which a
worker sends, may run it: the user's own allow is refused, and their deny cancels the request.

A prompt that another LLMClient's prompt started, to ask this LLMClient a question
(:mod:`smarter.apps.backoffice.llmtool.agents`), never waits: nobody is in its chat to agree, and the prompt that
asked can't wait for hours. A call that would wait is declined, and the LLM is told why.
"""

from typing import Optional

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    ChatCompletionMessageToolCallUnion,
)
from openai.types.completion_usage import CompletionUsage
from pydantic import JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.agents.chain import is_asked_by_agent
from smarter.apps.backoffice.llmtool.approvals.approvers import denied_text
from smarter.apps.backoffice.llmtool.approvals.context import (
    ApprovalDecision,
    current_approval_decision,
)
from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.backoffice.prompt.content_choices import SKIPPED_TEXT
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiToolConfirmation,
    PromptChatApiToolDecision,
)
from smarter.apps.backoffice.prompt.signals import (
    llm_tool_confirmation_answered,
    llm_tool_confirmation_requested,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    calling_message_usage,
    pending_tool_calls,
    tool_calls_of,
    tool_result_message,
    with_arguments,
    with_tool_call,
)
from smarter.apps.backoffice.provider.services.text_completion.utils import (
    get_request_body,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType

from .approvals import ApprovalsMixin
from .const import (
    BLOCKED_TOOL_CALL_PLACEHOLDER,
    should_log,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

DECLINED = "declined"
"""The decision that a signal reports for a call that the user answered with a new message."""


ASKED_BY_AGENT_TEXT = (
    "This call did not run: it needs a person's agreement, and you are answering another assistant's question, "
    "with nobody in the chat to agree. Answer with what you have, and say what you couldn't do."
)
"""What the LLM is told of a call that waits for a person, in a prompt that another LLMClient's prompt started."""


def declined_text(tool_name: str) -> str:
    """
    Return the tool message that tells the LLM that the user declined a call.

    :param tool_name: The tool's name.
    :returns: The text.
    """
    text = f"The user declined this call of {tool_name}, so it did not run. Don't call it again unless the user asks."
    return text


def arguments_of_call(tool_call: ChatCompletionMessageToolCall) -> Optional[SmarterDictType]:
    """
    Return a tool call's arguments, by which its toolkit may say who must agree to it.

    :param tool_call: The call.
    :returns: The arguments, or None if they aren't a JSON object.
    """
    try:
        arguments = json.loads(tool_call.function.arguments or "{}")
    except json.JSONDecodeError:
        return None
    if not isinstance(arguments, dict):
        return None
    return arguments


class ConfirmationsMixin(ApprovalsMixin):
    """
    Pause a prompt before a tool call that the user or an approver must allow, and continue it with the answer.

    See the module's docstring.
    """

    def requested_decision(self) -> Optional[PromptChatApiToolDecision]:
        """
        Return the request's answer to a tool call that waits, if it has one.

        :returns: The decision, or None for an ordinary prompt.
        :raises SmarterValueError: If the request's ``confirmation`` is not a decision.
        """
        if not self.data:
            return None
        request_body = get_request_body(data=self.data)
        confirmation = request_body.get(_InternalKeys.CONFIRMATION_KEY)
        if confirmation is None:
            return None
        try:
            decision = PromptChatApiToolDecision.model_validate(confirmation)
        except ValidationError as e:
            raise SmarterValueError(
                "The request's confirmation must have a toolCallId, and a decision of allow or deny."
            ) from e
        return decision

    def waits_for_user(self, function_name: str) -> bool:
        """
        Return whether a call of the function waits for the user to allow it.

        :param function_name: The function that the LLM called.
        :returns: True for a tool whose toolkit says that the user must allow each call, e.g. an MCP tool whose
            MCPClient requires confirmation, unless an approver must allow it instead.
        """
        waits_for = self.tool_waits_for(function_name)
        return waits_for == ToolWait.USER

    def answer_tool_calls(self, tool_calls: list[ChatCompletionMessageToolCallUnion]) -> bool:
        """
        Answer a tool round's calls in order, until one that waits for the user or an approver.

        The LLM's questions come last, whatever their order, so that nothing else waits behind one. See
        :class:`~.content_choices.ContentChoicesMixin`.

        :param tool_calls: The calls that no tool message answers yet.
        :returns: True if every call was answered, False if the prompt paused.
        """
        questions: list[ChatCompletionMessageToolCall] = []
        for tool_call in tool_calls:
            if isinstance(tool_call, ChatCompletionMessageToolCall):
                if self.is_question(tool_call.function.name):
                    questions.append(tool_call)
                    continue
                screened = self.screen_tool_call(tool_call)
                if screened is None:
                    # a guardrail blocked it, and the LLM was told so.
                    continue
                tool_call = screened
                waits_for = self.tool_waits_for(tool_call.function.name, arguments_of_call(tool_call))
                if waits_for != ToolWait.NONE and is_asked_by_agent():
                    # another LLMClient asked this one: nobody is in its chat to agree, and its asker can't wait.
                    self.decline_tool_call(tool_call.id, tool_call.function.name, "deny", text=ASKED_BY_AGENT_TEXT)
                    continue
                if waits_for == ToolWait.APPROVER:
                    paused = self.pause_for_approval(tool_call)
                    if paused:
                        return False
                    # nobody may approve it, and the LLM was told so.
                    continue
                if waits_for == ToolWait.USER:
                    self.pause_for_confirmation(tool_call)
                    return False
            self.process_tool_call(tool_call)
        waits = self.ask_one_question(questions)
        return not waits

    def screen_tool_call(self, tool_call: ChatCompletionMessageToolCall) -> Optional[ChatCompletionMessageToolCall]:
        """
        Run the arguments Guardrails on a tool call, before it can wait for the user or run.

        A blocked call is answered with :data:`~.const.BLOCKED_TOOL_CALL_PLACEHOLDER`, so that the LLM can carry on
        without it, as it does when the user declines a call. A redacted call replaces the original in the thread,
        so that its confirmation, its run and the conversation's history all carry the redacted arguments. Arguments
        that are not a JSON object are left as they are, for :meth:`process_tool_call`.

        :param tool_call: The call that the LLM made.
        :returns: The call to run, which may be redacted, or None if a Guardrail blocked it.
        """
        try:
            arguments = json.loads(tool_call.function.arguments or "{}")
        except json.JSONDecodeError:
            return tool_call
        if not isinstance(arguments, dict):
            return tool_call
        function_name = tool_call.function.name
        tool_name = self.tool_display_name(function_name)
        screened = self.handle_arguments_guardrails(tool_name, arguments)
        if screened is None:
            # what the LLM would read was not what the user asked for, so it is not cached.
            self.prompt_cacheable = False
            self.append_message(
                tool_result_message(BLOCKED_TOOL_CALL_PLACEHOLDER, tool_call_id=tool_call.id, name=function_name)
            )
            return None
        if screened is arguments:
            return tool_call
        self.prompt_cacheable = False
        redacted = with_arguments(tool_call, json.dumps(screened))
        self.replace_tool_call(redacted)
        return redacted

    def replace_tool_call(self, tool_call: ChatCompletionMessageToolCall) -> None:
        """
        Replace a tool call, by its id, in the thread's last assistant message that makes it.

        :param tool_call: The new call.
        """
        messages = self.messages
        if not isinstance(messages, list):
            return
        for i in range(len(messages) - 1, -1, -1):
            for existing in tool_calls_of(messages[i]):
                if existing[OpenAIMessageKeys.TOOL_CALL_ID_KEY] == tool_call.id:
                    messages[i] = with_tool_call(messages[i], tool_call)
                    return

    def pause_for_confirmation(self, tool_call: ChatCompletionMessageToolCall) -> None:
        """
        Stop the prompt before a tool call, and ask the user to allow or deny it.

        :param tool_call: The call that waits.
        """
        function_name = tool_call.function.name
        dispatcher = self.tool_dispatcher()
        tool_name = dispatcher.display_name(function_name)
        resource_name = dispatcher.resource_name(function_name) or tool_name
        try:
            arguments: JsonValue = json.loads(tool_call.function.arguments or "{}")
        except json.JSONDecodeError:
            # the user sees the arguments as the LLM wrote them.
            arguments = tool_call.function.arguments
        self.confirmation = PromptChatApiToolConfirmation(
            toolCallId=tool_call.id,
            server=resource_name,
            tool=tool_name,
            arguments=arguments,
            canAlwaysAllow=dispatcher.can_always_allow(function_name),
        )
        # an answer that waits for the user is never cached.
        self.prompt_cacheable = False
        self.append_note(
            f"Waiting for you to allow {tool_name} of {resource_name} to run. Send a new message to decline it."
        )
        llm_tool_confirmation_requested.send(
            sender=self.harness,
            prompt=self.prompt,
            tool_call_id=tool_call.id,
            server=resource_name,
            tool=tool_name,
        )

    def decline_tool_call(
        self, tool_call_id: str, function_name: str, decision: str, text: Optional[str] = None
    ) -> None:
        """
        Tell the LLM that the user, or an approver, declined a tool call, which didn't run.

        :param tool_call_id: The id of the call.
        :param function_name: The function that the LLM called.
        :param decision: ``deny``, or :data:`DECLINED` for a call that the user answered with a new message.
        :param text: What the LLM is told, or None for the user's own decline.
        """
        tool_name = self.tool_display_name(function_name)
        if text is None:
            text = SKIPPED_TEXT if self.is_question(function_name) else declined_text(tool_name)
        self.append_message(tool_result_message(text, tool_call_id=tool_call_id, name=function_name))
        llm_tool_confirmation_answered.send(
            sender=self.harness,
            prompt=self.prompt,
            tool_call_id=tool_call_id,
            tool=tool_name,
            decision=decision,
        )

    def decline_pending_tool_calls(self) -> None:
        """
        Decline every tool call of the thread that waits, because the user sent a new message instead.

        Each tool call of a thread needs its tool message, or the LLM provider refuses the thread.
        """
        if not self.messages:
            return
        for tool_call in pending_tool_calls(self.messages):
            parsed = ChatCompletionMessageToolCall.model_validate(tool_call)
            self.decline_tool_call(parsed.id, parsed.function.name, DECLINED)

    def resume_tool_round(self, decision: PromptChatApiToolDecision) -> bool:
        """
        Answer the tool call that the prompt paused for, then the rest of its round.

        :param decision: The user's answer.
        :returns: True if every call of the round was answered, False if the prompt paused again.
        :raises SmarterValueError: If the decision doesn't answer the call that waits.
        """
        if not self.messages:
            raise SmarterValueError("Nothing waits for your confirmation in this session.")
        pending = [ChatCompletionMessageToolCall.model_validate(call) for call in pending_tool_calls(self.messages)]
        # the LLM's questions are asked after every other call, so the first of the others is the one that waits.
        confirmable = [call for call in pending if not self.is_question(call.function.name)]
        if not confirmable:
            raise SmarterValueError("Nothing waits for your confirmation in this session.")
        waiting = confirmable[0]
        if waiting.id != decision.toolCallId:
            raise SmarterValueError("The confirmation's toolCallId is not the tool call that waits.")
        approval_decision = self.approver_decision_for(waiting)
        # the round's calls are charged with the tokens of the model call that chose them, which ran in an earlier
        # request: an approver's decision carries them, and so does the message that made the calls.
        if approval_decision is not None:
            self.use_tokens_of(approval_decision)
        else:
            self.use_tokens_of_calling_message(waiting.id)
        # the user answered, so the call no longer waits, whatever the toolkit says of it.
        self.prompt_cacheable = False
        self.serialized_tool_calls = []
        if decision.decision == "allow":
            tool_name = self.tool_display_name(waiting.function.name)
            llm_tool_confirmation_answered.send(
                sender=self.harness,
                prompt=self.prompt,
                tool_call_id=waiting.id,
                tool=tool_name,
                decision=decision.decision,
            )
            if decision.always:
                self.tool_dispatcher().allow_always(waiting.function.name)
            self.process_tool_call(waiting)
        elif approval_decision is not None:
            tool_name = self.tool_display_name(waiting.function.name)
            text = denied_text(tool_name, approval_decision)
            self.decline_tool_call(waiting.id, waiting.function.name, decision.decision, text)
        else:
            self.decline_tool_call(waiting.id, waiting.function.name, decision.decision)
        rest: list[ChatCompletionMessageToolCallUnion] = []
        for tool_call in pending:
            if tool_call.id != waiting.id:
                rest.append(tool_call)
        answered = self.answer_tool_calls(rest)
        return answered

    def use_tokens_of(self, approval_decision: ApprovalDecision) -> None:
        """
        Take the tokens of the model call that chose a tool that waited for an approver, for the tool's charge.

        That model call ran in the request that waited, so this run, in the worker, has made none yet.

        :param approval_decision: The approver's decision, with that model call's tokens, if the request kept them.
        """
        if approval_decision.prompt_tokens is not None:
            self.prompt_tokens = approval_decision.prompt_tokens
        if approval_decision.completion_tokens is not None:
            self.completion_tokens = approval_decision.completion_tokens
        if approval_decision.total_tokens is not None:
            self.total_tokens = approval_decision.total_tokens

    def use_tokens_of_calling_message(self, tool_call_id: str) -> None:
        """
        Take the tokens of the model call that made a tool call, as its message keeps them, for the round's charges.

        A thread that is older than the field keeps no counts: its calls are charged zero tokens, since a charge needs
        all three counts.

        :param tool_call_id: The id of the tool call that waited.
        """
        usage = calling_message_usage(self.messages or [], tool_call_id)
        if usage is None:
            usage = CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
        self.prompt_tokens = usage.prompt_tokens
        self.completion_tokens = usage.completion_tokens
        self.total_tokens = usage.total_tokens

    def approver_decision_for(self, waiting: ChatCompletionMessageToolCall) -> Optional[ApprovalDecision]:
        """
        Return the approver's decision of a tool call that waits, which only the worker that finishes the prompt holds.

        A call that waits for an approver may be answered only with the decision of its own request. A call that waits
        for the user has no such decision.

        :param waiting: The call that waits.
        :returns: The approver's decision, or None for a call that waits for the user.
        :raises SmarterValueError: If the call waits for an approver, and the decision is not its request's.
        """
        approval_decision = current_approval_decision()
        waits_for_approver = self.tool_waits_for(waiting.function.name) == ToolWait.APPROVER
        if approval_decision is None and not waits_for_approver:
            return None
        if approval_decision is None or approval_decision.tool_call_id != waiting.id:
            raise SmarterValueError("An approver decides this tool call.")
        return approval_decision


__all__ = ["ConfirmationsMixin", "DECLINED", "declined_text"]
