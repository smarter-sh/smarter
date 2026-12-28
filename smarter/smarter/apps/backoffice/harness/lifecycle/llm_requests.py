"""
Ask the LLM: send the prompt's first request, then answer its tool calls round by round.

:meth:`LLMRequestsMixin.send_first_request` sends the prepared thread, with the tools that the LLM may call, through
the Provider's api. An answer without tool calls is the final one, and the output guardrails run on it.

An answer with tool calls goes to :meth:`LLMRequestsMixin.run_tool_rounds`: it runs each tool, adds the results to the
thread, and asks the LLM again, which may call more tools, until it answers in text or reaches
``smarter_settings.max_tool_rounds``, or the larger number that one of its toolkits needs. The last request offers no
tools, so that the LLM answers. A tool call that
needs the person, whether to allow it or to answer a question, pauses the prompt, and the person's answer resumes it
in the next prompt (:meth:`LLMRequestsMixin.continue_prompt`). A call that needs an approver pauses it too, and the
approver's decision resumes it in a worker. Until then, each prompt of the session is answered by
:meth:`LLMRequestsMixin.answer_while_approval_waits`.

Every response is charged and recorded as it arrives. :meth:`LLMRequestsMixin.completion_kwargs` builds each
request's settings: the model, the messages, the temperature, the maximum tokens and the reasoning effort.
"""

from typing import Optional

from openai.types.chat.chat_completion import ChatCompletion
from openai.types.chat.chat_completion_message import ChatCompletionMessage
from openai.types.chat.chat_completion_message_custom_tool_call import (
    ChatCompletionMessageCustomToolCall,
)
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCallUnion,
)

from smarter.apps.backoffice.harness.base.const import (
    OPENAI_TOOL_CHOICE,
    should_log,
)
from smarter.apps.backoffice.harness.signals import (
    ANSWERED_BY_APPROVAL,
    WAITS_FOR_ANSWER,
    WAITS_FOR_APPROVER,
    WAITS_FOR_USER,
    llm_tool_round_finished,
    llm_tool_round_started,
    llm_tool_rounds_exhausted,
    prompt_answered_locally,
    prompt_paused,
    prompt_resumed,
)
from smarter.apps.backoffice.llmtool.approvals.context import (
    CANCELLED,
)
from smarter.apps.backoffice.llmtool.models import ToolCallApproval
from smarter.apps.backoffice.llmtool.tasks.queue import queue_decide_tool_call_approval
from smarter.apps.backoffice.mcpserver.services.acting_user import current_acting_user
from smarter.apps.backoffice.prompt.contract.models import PromptChatApiToolDecision
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    tool_rounds_since_user,
)
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType, required

from .local_answers import LocalAnswersMixin

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


def called_function(tool_call: ChatCompletionMessageToolCallUnion) -> str:
    """
    Return the name of the function, or of the custom tool, that a tool call calls.

    :param tool_call: The LLM's tool call.
    :returns: The name.
    """
    if isinstance(tool_call, ChatCompletionMessageCustomToolCall):
        return tool_call.custom.name
    return tool_call.function.name


class LLMRequestsMixin(LocalAnswersMixin):
    """
    The step that sends the prompt's requests to the LLM, and answers its tool calls until it answers in text.

    - :meth:`send_first_request` sends the first request, and :meth:`run_tool_rounds` one after each round of tool
      calls.
    - :meth:`continue_prompt` resumes a prompt that paused for a tool call, with the person's or the approver's
      decision.
    - :meth:`answer_while_approval_waits` answers a prompt that arrives before the approver decides.
    """

    def completion_kwargs(self, offer_tools: bool) -> SmarterDictType:
        """
        Return the keyword arguments of a request to ``openai.chat.completions.create()``.

        :param offer_tools: Whether the request offers the LLM the prompt's tools.
        :returns: The request's model, messages, temperature, maximum completion tokens and
            reasoning effort, and its tools and tool choice when it offers them.
        """
        kwargs: SmarterDictType = {
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: self.openai_messages,
            _InternalKeys.TEMPERATURE_KEY: self.temperature,
            _InternalKeys.MAX_COMPLETION_TOKENS_KEY: self.max_completion_tokens,
        }
        reasoning_effort = getattr(self, "reasoning_effort", None)
        if reasoning_effort:
            kwargs[_InternalKeys.REASONING_EFFORT_KEY] = reasoning_effort
        if offer_tools:
            # tool_choice is only provided with tools, otherwise OpenAI's api answers 400:
            # 'Invalid value 'tool_choice' is only allowed when 'tools' are specified.'
            kwargs[_InternalKeys.TOOLS_KEY] = self.tools
            kwargs[_InternalKeys.TOOL_CHOICE] = OPENAI_TOOL_CHOICE
        return kwargs

    def send_first_request(self) -> ChatCompletionMessage:
        """
        Send the prompt's first request, then charge and record its response.

        A response without tool calls is the final answer, so the output guardrails run on it.

        :returns: The response's message, whose ``tool_calls`` are answered by :meth:`run_tool_rounds`.
        :raises SmarterValueError: If the response is not a ChatCompletion.
        """
        completions_kwargs = self.completion_kwargs(offer_tools=bool(self.tools))
        # only the first request is pruned: a tool round sends its settings as they are.
        completions_kwargs = self.prune_empty_values(completions_kwargs)
        # its messages are the conversation's: a model that rejects it as too long gets it compacted.
        self.compactable(completions_kwargs)
        logger.debug(
            "openai.chat.completions.create() completions_kwargs: %s",
            completions_kwargs,
        )

        first_response = self.create_first_completion(completions_kwargs)
        if not isinstance(first_response, ChatCompletion):
            raise SmarterValueError(
                f"{self.formatted_class_name}: first_response must be a ChatCompletion, got {type(first_response)}"
            )
        if first_response.choices and first_response.choices[0].message.tool_calls is None:
            # this is the final response, so the output guardrails run on it
            first_response = self.handle_output_guardrails(first_response)
        self.first_response = first_response
        self.handle_response()
        self.append_openai_response(first_response)
        response_message = first_response.choices[0].message
        if not isinstance(response_message, ChatCompletionMessage):
            raise SmarterValueError(
                f"{self.formatted_class_name}: response_message must be a ChatCompletionMessage, got {type(response_message)}"
            )
        return response_message

    def check_request_settings(self) -> None:
        """
        Check the types of the settings that each tool round's request sends.

        :raises SmarterConfigurationError: If the model, messages, temperature or maximum
            completion tokens has the wrong type.
        """
        if not isinstance(self.model, str):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: model must be a string, got {type(self.model)}"
            )
        if not isinstance(self.openai_messages, list):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: openai_messages must be a list, got {type(self.openai_messages)}"
            )
        if not isinstance(self.temperature, (float, int)):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: temperature must be a float or int, got {type(self.temperature)}"
            )
        if not isinstance(self.max_completion_tokens, int):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: max_completion_tokens must be an int, got {type(self.max_completion_tokens)}"
            )

    def run_tool_rounds(self, tool_calls: list[ChatCompletionMessageToolCallUnion], tool_rounds: int = 1) -> None:
        """
        Answer the LLM's tool calls, and send their results back, until the LLM answers without calling a tool.

        The LLM may call more tools, e.g. an image search with the place that a forecast named,
        until :meth:`most_tool_rounds` requests have offered them. The last request
        doesn't offer them, so that the LLM answers.

        A call that waits for the user pauses the prompt: one that they must allow (see
        :class:`~smarter.apps.backoffice.harness.base.confirmations.ConfirmationsMixin`), whose answer continues it, or
        a question (see :class:`~smarter.apps.backoffice.harness.base.content_choices.ContentChoicesMixin`), which their
        next message answers.

        :param tool_calls: The tool calls of the first response, or none, for a prompt that continues
            a paused one, whose calls are answered.
        :param tool_rounds: How many requests offered tools so far.
        :raises SmarterValueError: If a response is not a ChatCompletion.
        """
        logger.debug(
            "%s tool calls detected, preparing second request",
            len(tool_calls),
        )
        self.iteration = 2
        if self.serialized_tool_calls is None:
            self.serialized_tool_calls = []

        while True:
            if tool_calls:
                # the calls of a prompt that continues a paused round were announced when the round started.
                function_names = [called_function(tool_call) for tool_call in tool_calls]
                llm_tool_round_started.send(
                    sender=self.run_tool_rounds,
                    prompt=self.prompt,
                    tool_round=tool_rounds,
                    function_names=function_names,
                )
            answered = self.answer_tool_calls(tool_calls or [])
            if not answered:
                # a call waits for the user, so the prompt pauses.
                self.announce_pause()
                return
            llm_tool_round_finished.send(sender=self.run_tool_rounds, prompt=self.prompt, tool_round=tool_rounds)
            # once a tool's result is in the thread, some tools are withdrawn, e.g. the one that saves a fact.
            self.withdraw_tools_after_results()
            # a checkout ends an order's cart step, and raises InterviewTurn with the step that follows it.
            self.interview.after_tool_calls()

            self.prep_second_request()
            self.check_request_settings()
            has_tools = bool(self.tools)
            offer_tools = has_tools and tool_rounds < self.most_tool_rounds()
            if has_tools and not offer_tools:
                # the LLM still calls tools after the most rounds that offer them, so this request offers none.
                llm_tool_rounds_exhausted.send(sender=self.run_tool_rounds, prompt=self.prompt, tool_rounds=tool_rounds)
            completions_kwargs = self.compactable(self.completion_kwargs(offer_tools))
            if offer_tools:
                response = self.create_first_completion(completions_kwargs)
            else:
                response = self.create_completion(completions_kwargs)
            if not isinstance(response, ChatCompletion):
                raise SmarterValueError(
                    f"{self.formatted_class_name}: second_response must be a ChatCompletion, got {type(response)}"
                )
            self.second_response = response
            message = response.choices[0].message if response.choices else None
            if offer_tools and message is not None and message.tool_calls:
                # another round: charge and record this response, then answer its tool calls.
                self.handle_response()
                self.append_openai_response(response)
                tool_calls = message.tool_calls
                tool_rounds += 1
                self.iteration += 1
                logger.debug(
                    "%s more tool calls in round %s",
                    len(tool_calls),
                    tool_rounds,
                )
                continue
            # the final answer. Note that it is recorded before it is charged, the reverse of a
            # tool round's order above.
            response = self.handle_output_guardrails(response)
            self.second_response = response
            self.append_openai_response(response)
            self.handle_response()
            break

    def waits_for(self) -> str:
        """
        Return what a paused prompt is waiting for: the person's answer or decision, or an approver's decision.

        :returns: One of the ``WAITS_FOR_*`` constants of the ``prompt_paused`` signal.
        """
        if self.content_choice is not None:
            return WAITS_FOR_ANSWER
        if self.confirmation is not None and self.confirmation.waitsFor == WAITS_FOR_APPROVER:
            return WAITS_FOR_APPROVER
        return WAITS_FOR_USER

    def announce_pause(self) -> None:
        """Send the ``prompt_paused`` signal, with what the prompt waits for."""
        prompt_paused.send(sender=self.announce_pause, prompt=self.prompt, waits_for=self.waits_for())

    def continue_prompt(self, decision: PromptChatApiToolDecision) -> None:
        """
        Continue the prompt that the session's last prompt paused, with the decision on its tool call.

        :param decision: The user's answer.
        """
        prompt_resumed.send(sender=self.continue_prompt, prompt=self.prompt, decision=decision.decision)
        answered = self.resume_tool_round(decision)
        if answered:
            # the LLM's request for tools was sent and charged by the paused prompt.
            thread = required(self.messages, "messages")
            tool_rounds = tool_rounds_since_user(thread)
            self.run_tool_rounds([], tool_rounds=max(tool_rounds, 1))
            return
        # another call of the round waits, and the LLM was not called: the response says so.
        self.announce_pause()
        waits_for = self.waits_for()
        if waits_for == WAITS_FOR_ANSWER:
            paused = self.local_completion("answer_required", "Waiting for you to answer a question.", "stop")
        elif waits_for == WAITS_FOR_APPROVER:
            content = "Waiting for an approver to allow or deny a tool call."
            paused = self.local_completion("approval_required", content, "stop")
        else:
            content = "Waiting for you to allow or deny a tool call."
            paused = self.local_completion("confirmation_required", content, "stop")
        self.answer_locally(paused)

    def answer_while_approval_waits(
        self, approval: ToolCallApproval, decision: Optional[PromptChatApiToolDecision]
    ) -> None:
        """
        Answer a prompt that arrives while the session's tool call waits for an approver.

        The LLM is not called, and the thread doesn't change. A deny of the call that waits cancels its request, which
        a worker decides as a denial, and the worker's prompt then tells the LLM. Anything else, a new message or an
        allow, is answered with the request that still waits, so that the chat shows it again.

        :param approval: The request that waits.
        :param decision: The prompt's answer to a tool call, if it has one.
        """
        self.prepare_waiting_prompt()
        cancels = decision is not None and decision.decision == "deny" and decision.toolCallId == approval.tool_call_id
        if cancels:
            acting = current_acting_user()
            acting_id = acting.pk if acting is not None else None
            queue_decide_tool_call_approval(approval.pk, ToolCallApproval.Status.DENIED, acting_id, CANCELLED)
            logger.info("request %s for approval was cancelled", approval.pk)
            content = f"You cancelled the request to run {approval.tool_name}."
            answer = self.local_completion("approval_cancelled", content, "stop")
        else:
            self.confirmation = self.approval_confirmation(approval)
            content = f"Waiting for an approver to allow {approval.tool_name} to run. You may cancel the request."
            answer = self.local_completion("approval_pending", content, "stop")
        prompt_answered_locally.send(
            sender=self.answer_while_approval_waits, prompt=self.prompt, answered_by=ANSWERED_BY_APPROVAL
        )
        # nothing that the session's client sees may be cached.
        self.prompt_cacheable = False
        self.answer_locally(answer)

    def answer_locally(self, answer: ChatCompletion) -> None:
        """
        Make an answer that Smarter wrote the prompt's response, without adding it to the thread.

        :param answer: The answer.
        """
        self.first_response = answer
        self.first_iteration[_InternalKeys.RESPONSE_KEY] = json.loads(answer.model_dump_json())


__all__ = ["LLMRequestsMixin"]
