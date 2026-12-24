"""
Have the LLM fill in a step of the LLMClient's Interview when the person reaches it: the step's ``generate``.

Smarter sends the LLMClient's model the conversation so far, the LLMClient's tools, and :data:`FILL_STEP`, with
the step's instructions. The LLM may call the LLMClient's tools first, e.g. a plugin that looks the options up, for
up to ``smarter_settings.max_tool_rounds`` requests. The last request requires :data:`FILL_STEP`. Its arguments are
checked as a manifest's own options are (:func:`~smarter.apps.frontoffice.interview.llm.generation.generated_step`), and the output
Guardrails screen them, as they screen the LLM's own questions.

The requests, the tool calls and their results join the thread, as a prompt's do, so the workbench shows them, and the
LLM reads them later in the conversation. Every tool call is answered, so the thread stays one that the LLM accepts.
The tokens are charged with Smarter's reply: see :attr:`InterviewGenerationMixin.interview_usage`.

A failure, e.g. an error of the LLM provider, or options that don't fit the step, returns None: the Interview then
shows the step's own options, or skips it. See
:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.interview.interviews.InterviewsMixin`.
"""

import json
from typing import TYPE_CHECKING, Optional, cast

from openai.types.chat import ChatCompletionMessageToolCall
from openai.types.completion_usage import CompletionUsage
from pydantic import ValidationError

from smarter.apps.backoffice.prompt.contract.models import PromptChatApiContentChoice
from smarter.apps.backoffice.prompt.receivers import prompt_id
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api import (
    ProviderRejection,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.completions import (
    CompletionsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.confirmations import (
    ConfirmationsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.messages import (
    provider_messages,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    tool_result_message,
)
from smarter.apps.frontoffice.interview.engine.notes import NOTE_SOURCE
from smarter.apps.frontoffice.interview.llm.generation import (
    FILL_STEP,
    fill_tool,
    generated_step,
    generation_instructions,
)
from smarter.apps.frontoffice.interview.manifest.enum import SAMInterviewStepType
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.steps import content_choice_for
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterException
from smarter.lib import logging
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.openai.messages import assistant_message_of, system_message
from smarter.lib.typing import SmarterDictType, required

if TYPE_CHECKING:
    # for the type checker alone: the compaction mixin imports the request mixins, which import this package.
    from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.mixin import (
        CompactionMixin,
    )

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

FILLED_TEXT = "Smarter shows the step to the user."
"""The result of the LLM's call of FILL_STEP, which every tool call needs."""

REFUSED_TOOL_TEXT = "This tool can't be used to fill in a step."
"""The result of a call of a tool that waits for the user, e.g. a question, or an MCP tool that they must allow."""


class StepGenerationError(SmarterException):
    """The LLM didn't fill in a step of an Interview."""


def failure_reason(error: Exception, rejection: Optional[ProviderRejection] = None) -> str:
    """
    Return why the LLM failed to fill in a step, for the prompt engineer's note.

    :param error: What :meth:`InterviewGenerationMixin.fill_in` raised.
    :param rejection: The error, as the provider's api describes it, if it is the provider's.
    :returns: The reason, as a clause, without the platform's internal details.
    """
    if isinstance(error, StepGenerationError):
        return error.message
    if isinstance(error, SAMValidationError):
        return f"what it filled in doesn't fit the step: {error.message}"
    if isinstance(error, ValidationError):
        return "what it filled in doesn't have the shape that the step needs."
    if rejection is not None:
        return f"the LLM provider failed ({type(error).__name__})."
    return f"{type(error).__name__}."


class InterviewGenerationMixin(ConfirmationsMixin):
    """
    Have the LLM fill in a step of the LLMClient's Interview.

    See the module's docstring.
    """

    interview_usage: Optional[CompletionUsage] = None
    """The tokens of the LLM's requests for the Interview, which Smarter's reply is charged with."""

    resource_tools_offered: bool = False
    """Whether the LLMClient's tools are offered already, once for each prompt, which may fill in several steps."""

    def append_interview_note(self, content: str) -> None:
        """
        Append a note about what the Interview did, which Smarter Chat displays in the Interview's own style.

        :param content: The note.
        """
        self.append_note(content, source=NOTE_SOURCE)

    def add_interview_usage(self, usage: Optional[CompletionUsage]) -> None:
        """
        Add the tokens of one of the LLM's requests for the Interview to :attr:`interview_usage`.

        :param usage: The request's usage, if its response has one.
        """
        if usage is None:
            return
        total = self.interview_usage
        if total is None:
            self.interview_usage = usage
            return
        self.interview_usage = CompletionUsage(
            prompt_tokens=total.prompt_tokens + usage.prompt_tokens,
            completion_tokens=total.completion_tokens + usage.completion_tokens,
            total_tokens=total.total_tokens + usage.total_tokens,
        )

    def generate_step(self, step: SAMInterviewSpecStep) -> tuple[Optional[SAMInterviewSpecStep], list[str], str]:
        """
        Have the LLM fill in a step.

        :param step: The step, with ``generate``.
        :returns: The step that is shown, or None if the LLM failed to fill it in; the tools that the LLM called; and
            why it failed, or empty.
        """
        tools_called: list[str] = []
        try:
            shown = self.fill_in(step, tools_called)
        except Exception as error:  # pylint: disable=broad-exception-caught
            # the provider's api describes its own errors; Smarter's, and a step that doesn't fit, are expected too.
            rejection = self.provider_api.rejection_of(error)
            expected = isinstance(error, (SmarterException, ValueError, KeyError))
            if rejection is None and not expected:
                raise
            logger.warning(
                "prompt %s: the LLM failed to fill in step %s of an Interview: %s",
                prompt_id(self.prompt),
                step.name,
                type(error).__name__,
            )
            return None, tools_called, failure_reason(error, rejection)
        return shown, tools_called, ""

    def fill_in(self, step: SAMInterviewSpecStep, tools_called: list[str]) -> SAMInterviewSpecStep:
        """
        Send the LLM the requests that fill in a step, and run the tools that it calls.

        :param step: The step, with ``generate``.
        :param tools_called: The names of the tools that the LLM called, which this adds to.
        :returns: The step that is shown.
        :raises StepGenerationError: If the LLM answers without filling it in, or a Guardrail blocks what it filled in.
        :raises ValueError: If what it filled in doesn't fit the step.
        :raises Exception: The provider's error, if it fails.
        """
        generate = required(step.generate, "generate")
        if not self.resource_tools_offered:
            # a prompt that skips a step fills in the next one too: its tools, and its plugins' instructions in the
            # thread, are added once. The first step's instructions select the plugins.
            self.offer_resource_tools(generate.instructions)
            self.resource_tools_offered = True
        tools = list(self.tools or [])
        tools.append(fill_tool(step))
        instructions = system_message(generation_instructions(step))
        # process_tool_call() records each call that it runs, as the prompt's own tool rounds do.
        if self.serialized_tool_calls is None:
            self.serialized_tool_calls = []
        named_fill = {"type": "function", "function": {"name": FILL_STEP}}
        # the harness that this mixin is part of also sends requests with CompletionsMixin, which comes later in its
        # method resolution order: see SmarterHarness. cast() says so to the type checker.
        harness = cast(CompletionsMixin, self)
        # and so does CompactionMixin, whose limit sends the conversation as the prompt's own requests do.
        history_characters = cast("CompactionMixin", self).history_character_limit()
        rounds = 0
        while True:
            rounds += 1
            is_last = rounds >= smarter_settings.max_tool_rounds
            # every request but the last lets the LLM call the LLMClient's tools. The last one requires FILL_STEP.
            tool_choice: object = "required"
            if is_last:
                tool_choice = named_fill
            messages = provider_messages(required(self.messages, "messages"), max_characters=history_characters)
            messages.append(instructions)
            completions_kwargs: SmarterDictType = {
                _InternalKeys.MODEL_KEY: self.model,
                _InternalKeys.MESSAGES_KEY: messages,
                _InternalKeys.TOOLS_KEY: tools,
                _InternalKeys.TOOL_CHOICE: tool_choice,
            }
            response = harness.create_completion(completions_kwargs)
            self.add_interview_usage(response.usage)
            if response.usage is not None:
                # a tool call is charged the tokens of the response that made it, as an ordinary prompt's is: see
                # handle_response(). Smarter's reply sets them to the Interview's tokens again.
                self.prompt_tokens = response.usage.prompt_tokens
                self.completion_tokens = response.usage.completion_tokens
                self.total_tokens = response.usage.total_tokens
            message = None
            if response.choices:
                message = response.choices[0].message
            if message is None or not message.tool_calls:
                raise StepGenerationError("the LLM answered without filling in the step.")
            self.append_message(assistant_message_of(message))
            fill_call = self.answer_generation_calls(message.tool_calls, tools_called)
            if fill_call is not None:
                return self.filled_step(step, fill_call)
            if is_last:
                raise StepGenerationError("the LLM didn't fill in the step.")

    def answer_generation_calls(
        self, tool_calls: list, tools_called: list[str]
    ) -> Optional[ChatCompletionMessageToolCall]:
        """
        Run the LLM's tool calls, and answer each one in the thread, except its call of :data:`FILL_STEP`.

        :param tool_calls: The calls of one response.
        :param tools_called: The names of the tools that the LLM called, which this adds to.
        :returns: The call of FILL_STEP, if the LLM made one, which :meth:`filled_step` answers.
        """
        fill_call: Optional[ChatCompletionMessageToolCall] = None
        for tool_call in tool_calls:
            if not isinstance(tool_call, ChatCompletionMessageToolCall):
                continue
            function_name = tool_call.function.name
            if function_name == FILL_STEP:
                fill_call = tool_call
                continue
            is_refused = self.is_question(function_name) or not self.is_offered(function_name)
            if is_refused:
                self.append_message(tool_result_message(REFUSED_TOOL_TEXT, tool_call.id, function_name))
                continue
            screened = self.screen_tool_call(tool_call)
            if screened is None:
                # a Guardrail blocked it, and the LLM was told so.
                continue
            if self.waits_for_user(function_name):
                self.append_message(tool_result_message(REFUSED_TOOL_TEXT, tool_call.id, function_name))
                continue
            tools_called.append(self.tool_display_name(function_name))
            self.process_tool_call(screened)
        return fill_call

    def filled_step(self, step: SAMInterviewSpecStep, fill_call: ChatCompletionMessageToolCall) -> SAMInterviewSpecStep:
        """
        Return the step as the LLM filled it in, once the output Guardrails have screened it, and answer the call.

        :param step: The step, with ``generate``.
        :param fill_call: The LLM's call of :data:`FILL_STEP`.
        :returns: The step that is shown.
        :raises StepGenerationError: If a Guardrail blocks what the LLM filled in.
        :raises ValueError: If it doesn't fit the step.
        """
        # the call is answered first, so that the thread has a result for it whatever happens next.
        self.append_message(tool_result_message(FILLED_TEXT, fill_call.id, FILL_STEP))
        arguments = json.loads(fill_call.function.arguments or "{}")
        shown = generated_step(step, arguments)
        choice = content_choice_for(shown, "")
        screened = self.screen_question(choice)
        if screened is None:
            raise StepGenerationError("a Guardrail blocked what the LLM filled in.")
        if screened is choice:
            return shown
        return step_of_screened(shown, screened)


def step_of_screened(step: SAMInterviewSpecStep, choice: PromptChatApiContentChoice) -> SAMInterviewSpecStep:
    """
    Return a step with the texts that a Guardrail redacted.

    :param step: The step as the LLM filled it in.
    :param choice: Its question, as the output Guardrails redacted it.
    :returns: The step, with the redacted question and options.
    """
    options = None
    if step.type == SAMInterviewStepType.PAIR.value:
        options = []
        for option in choice.options:
            options.append(option.content)
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        options = []
        for option in choice.options:
            options.append(option.title)
    redacted = step.model_copy(update={"prompt": choice.question, "options": options})
    return redacted


__all__ = ["InterviewGenerationMixin", "StepGenerationError", "failure_reason", "step_of_screened"]
