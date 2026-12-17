"""
Ask the user to allow or deny an MCP tool call before it runs.

An MCPClient's ``requireConfirmation`` patterns, and its ``confirmDestructive`` flag, say which of
its tools wait for the user (see :func:`smarter.apps.mcpclient.toolkit.needs_confirmation`). When
the LLM calls one, the harness answers the calls before it, then pauses: the prompt's response
carries the call in its ``confirmation``, and the conversation's thread is saved with the call
unanswered.

The session's next prompt answers it. A prompt with a ``confirmation`` decision (see
:class:`~smarter.apps.prompt.contract.models.PromptChatApiToolDecision`) runs the call, or tells
the LLM that the user declined it, then answers the round's other calls, which may pause again,
and continues the prompt. A prompt with a new message instead declines every call that waits, so
that each tool call of the thread keeps its answer.

The state is the thread itself, which the server stores. No table records a pause, and whoever can
send the session's next prompt may answer it. The request, decision included, is journaled with
the prompt.
"""

from typing import Optional

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    ChatCompletionMessageToolCallUnion,
)
from pydantic import JsonValue, ValidationError

from smarter.apps.prompt.contract.models import (
    PromptChatApiToolConfirmation,
    PromptChatApiToolDecision,
)
from smarter.apps.prompt.signals import (
    llm_tool_confirmation_answered,
    llm_tool_confirmation_requested,
)
from smarter.apps.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.const import (
    should_log,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.tool_calls import (
    ToolCallsMixin,
)
from smarter.apps.provider.services.text_completion.lib.thread import (
    pending_tool_calls,
    tool_result_message,
)
from smarter.apps.provider.services.text_completion.utils import get_request_body
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)

DECLINED = "declined"
"""The decision that a signal reports for a call that the user answered with a new message."""


def declined_text(tool_name: str) -> str:
    """
    Return the tool message that tells the LLM that the user declined a call.

    :param tool_name: The tool's name.
    :returns: The text.
    """
    text = f"The user declined this call of {tool_name}, so it did not run. Don't call it again unless the user asks."
    return text


class ConfirmationsMixin(ToolCallsMixin):
    """
    Pause a prompt before an MCP tool call that the user must allow, and continue it with the user's answer.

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
        :returns: True for an MCP tool whose MCPClient requires confirmation.
        """
        if self.mcp_toolkit is None:
            return False
        function = self.mcp_toolkit.functions.get(function_name)
        if function is None:
            return False
        return function.confirm

    def answer_tool_calls(self, tool_calls: list[ChatCompletionMessageToolCallUnion]) -> bool:
        """
        Answer a tool round's calls in order, until one that waits for the user.

        :param tool_calls: The calls that no tool message answers yet.
        :returns: True if every call was answered, False if the prompt paused.
        """
        for tool_call in tool_calls:
            if isinstance(tool_call, ChatCompletionMessageToolCall) and self.waits_for_user(tool_call.function.name):
                self.pause_for_confirmation(tool_call)
                return False
            self.process_tool_call(tool_call)
        return True

    def pause_for_confirmation(self, tool_call: ChatCompletionMessageToolCall) -> None:
        """
        Stop the prompt before a tool call, and ask the user to allow or deny it.

        :param tool_call: The call that waits.
        """
        function_name = tool_call.function.name
        mcp_toolkit = self.mcp_toolkit
        if mcp_toolkit is None:
            raise SmarterValueError(f"{self.formatted_class_name}: only an MCP tool call can wait. This is a bug.")
        function = mcp_toolkit.functions[function_name]
        tool_name = function.tool_name or function_name
        try:
            arguments: JsonValue = json.loads(tool_call.function.arguments or "{}")
        except json.JSONDecodeError:
            # the user sees the arguments as the LLM wrote them.
            arguments = tool_call.function.arguments
        self.confirmation = PromptChatApiToolConfirmation(
            toolCallId=tool_call.id,
            server=function.mcpclient.name,
            tool=tool_name,
            arguments=arguments,
        )
        # an answer that waits for the user is never cached.
        self.prompt_cacheable = False
        self.append_note(
            f"Waiting for you to allow {tool_name} of the {function.mcpclient.name} MCP server to run. "
            "Send a new message to decline it."
        )
        llm_tool_confirmation_requested.send(
            sender=self.harness,
            prompt=self.prompt,
            tool_call_id=tool_call.id,
            server=function.mcpclient.name,
            tool=tool_name,
        )

    def decline_tool_call(self, tool_call_id: str, function_name: str, decision: str) -> None:
        """
        Tell the LLM that the user declined a tool call, which didn't run.

        :param tool_call_id: The id of the call.
        :param function_name: The function that the LLM called.
        :param decision: ``deny``, or :data:`DECLINED` for a call that the user answered with a new message.
        """
        tool_name = self.tool_display_name(function_name)
        self.append_message(
            tool_result_message(declined_text(tool_name), tool_call_id=tool_call_id, name=function_name)
        )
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
        pending = pending_tool_calls(self.messages)
        if not pending:
            raise SmarterValueError("Nothing waits for your confirmation in this session.")
        waiting = ChatCompletionMessageToolCall.model_validate(pending[0])
        if waiting.id != decision.toolCallId:
            raise SmarterValueError("The confirmation's toolCallId is not the tool call that waits.")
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
            self.process_tool_call(waiting)
        else:
            self.decline_tool_call(waiting.id, waiting.function.name, decision.decision)
        rest: list[ChatCompletionMessageToolCallUnion] = []
        for tool_call in pending[1:]:
            rest.append(ChatCompletionMessageToolCall.model_validate(tool_call))
        answered = self.answer_tool_calls(rest)
        return answered


__all__ = ["ConfirmationsMixin", "DECLINED", "declined_text"]
