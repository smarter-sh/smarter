"""
Read the typed value of an Interview's ``field`` step whose format has one: an address, or a date and time.

A field keeps the person's own words as its answer. Two formats also have a value that a program can use without
reading those words again: an ``address`` field's parts, which the LLM sorts (:mod:`smarter.apps.frontoffice.interview.formats.addresses`),
and a ``datetime`` field's moment, as ISO 8601 with its offset from UTC (:mod:`smarter.apps.frontoffice.interview.formats.datetimes`).
:meth:`InterviewFieldsMixin.field_value_error` reads the value once the answer has passed the format's own checks, and
keeps it in :attr:`InterviewSession.values <smarter.apps.frontoffice.interview.models.InterviewSession.values>`, by step name. The
run's record gives it to the submit tool as the answer's ``value``.

An address the LLM can't complete, e.g. one without a city, isn't saved: Smarter asks the person for the missing part,
and asks the step again, as it does for any answer that doesn't fit. The LLM's tokens are charged with Smarter's reply,
as a quiz's grading is: see :attr:`InterviewGenerationMixin.interview_usage
<smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_generation.InterviewGenerationMixin.interview_usage>`.

A field of any format may name a ``validator.tool``, which :meth:`InterviewFieldsMixin.validate_field` calls once the
answer has its typed value. The tool may refuse the answer, replace its value, or suggest the values that it could be,
which the person picks by number (:mod:`smarter.apps.frontoffice.interview.modes.validations`). Smarter calls it, as it calls the
Interview's ``submit.tool``, as though the LLM had (:meth:`InterviewFieldsMixin.call_interview_tool`), so that the call
takes the path of every tool call: the arguments Guardrails screen it, the tool's charges are recorded and journaled,
and the call and its result join the thread, where the workbench shows them.
"""

import json
from typing import Optional, cast
from uuid import uuid4

from openai.types.chat import ChatCompletionMessage, ChatCompletionMessageToolCall
from openai.types.chat.chat_completion_message_tool_call import Function
from pydantic import BaseModel, Field, JsonValue

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.receivers import prompt_id
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.completions import (
    CompletionsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.const import (
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_generation import (
    InterviewGenerationMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    tool_call_id_of,
    tool_result_message,
)
from smarter.apps.core.account.models import SmarterBudgetExceededError
from smarter.apps.frontoffice.interview.engine.notes import sorted_address_note
from smarter.apps.frontoffice.interview.formats.addresses import (
    InterviewAddress,
    address_error,
    address_from,
    address_messages,
)
from smarter.apps.frontoffice.interview.formats.datetimes import datetime_value
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewFieldFormat,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
    SAMInterviewSpecValidator,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    VALIDATION_FAILED_TEXT,
    InterviewValidation,
    failed,
    invalid_text,
    is_skipped,
    picked_suggestion,
    save_suggestions,
    suggestions_text,
    typed_value,
    validation_arguments,
    validation_of,
    value_text,
)
from smarter.common.exceptions import SmarterException
from smarter.lib import logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper
from smarter.lib.openai.messages import assistant_message_of
from smarter.lib.typing import SmarterDictType

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)

VALIDATE_CALL_ID_PREFIX = "smarter_interview_validate_"
"""The start of the id of a tool call that validates a field's answer.

A random suffix makes each call's id unique.
"""


class InterviewToolCall(BaseModel):
    """What happened to a call of a tool that an Interview names: its ``submit.tool``, or a field's validator."""

    offered: bool = Field(..., description="Whether the tool is one of the LLMClient's tools.")
    blocked: bool = Field(default=False, description="Whether a Guardrail blocked the call.")
    result: str = Field(default="", description="The tool's result, as the LLM reads it, if it ran.")
    error: str = Field(default="", description="The kind of error that the tool raised, if it failed.")


def words_as_saved(other: str, message: str) -> str:
    """
    Return the words of an answer as Smarter saves them, and as the LLM reads them.

    :param other: What the answer says the person wrote.
    :param message: The person's message, as the input Guardrails left it.
    :returns: The answer's words, or the message when the words aren't in it: a Guardrail redacted them, and the
        redacted message is what Smarter keeps.
    """
    if other and other not in message:
        return message
    return other


class InterviewFieldsMixin(InterviewGenerationMixin):
    """
    Read and keep the typed value of a field whose format is address or datetime.

    See the module's docstring.
    """

    def field_value_error(
        self, run: InterviewSession, step: SAMInterviewSpecStep, answer: PromptChatApiContentChoiceAnswer
    ) -> str:
        """
        Read the typed value of the answer to a field, keep it on the run, and return what is wrong with it.

        :param run: The run.
        :param step: A field whose answer passed its format's checks.
        :param answer: The answer.
        :returns: What the person should add to an address that lacks a part (see
            :func:`~smarter.apps.frontoffice.interview.formats.addresses.address_error`), in which case nothing is kept, or empty. A
            skipped field, and one whose format has no typed value, keep none.
        """
        words = words_as_saved(answer.other, self.input_text or "")
        # a new answer replaces any suggestions that waited for a pick.
        save_suggestions(run, step.name, [])
        value: Optional[JsonValue] = None
        skipped = is_skipped(step, words)
        if skipped:
            value = None
        elif step.field_format == SAMInterviewFieldFormat.ADDRESS.value:
            address = self.sort_address(step, words)
            error = address_error(address)
            if error:
                return error
            value = cast(InterviewAddress, address).model_dump(mode="json")
        elif step.field_format == SAMInterviewFieldFormat.DATETIME.value:
            value = datetime_value(step, words)
        if step.validator is not None and not skipped:
            validation = self.validate_field(run, step, words, value)
            if validation.status == "failed":
                return VALIDATION_FAILED_TEXT
            if validation.status == "invalid":
                return invalid_text(validation)
            if validation.status == "suggestions":
                save_suggestions(run, step.name, validation.suggestions)
                return suggestions_text(validation.suggestions)
            if validation.value is not None:
                value = json_value(validation)
        save_field_value(run, step.name, value)
        return ""

    def picked_answer(
        self, run: InterviewSession, step: SAMInterviewSpecStep, answer: PromptChatApiContentChoiceAnswer
    ) -> Optional[PromptChatApiContentChoiceAnswer]:
        """
        Return the answer that a person's reply of a number picks from the suggestions of a field's validator.

        The suggestion is saved as the field's typed value, and the answer's words are the suggestion as the person
        read it, which the record keeps, and the confirmation shows. The validator offered it, so it isn't called
        again, and the format's checks aren't run again either: a date and time suggested as ISO 8601 has its offset,
        for one, which the format's own checks don't accept.

        :param run: The run.
        :param step: The step that waits.
        :param answer: The person's answer.
        :returns: The answer, with the suggestion's words, or None if the step isn't a field whose suggestions wait,
            or the reply isn't the number of one of them.
        """
        if step.type != SAMInterviewStepType.FIELD.value or step.validator is None:
            return None
        words = words_as_saved(answer.other, self.input_text or "")
        suggestion = picked_suggestion(run, step, words)
        if suggestion is None:
            return None
        value = typed_value(step, suggestion)
        save_suggestions(run, step.name, [])
        save_field_value(run, step.name, suggestion)
        self.append_interview_note(f"The person picked suggestion {words.strip()} of step {step.name}'s validator.")
        picked = answer.model_copy(update={"other": value_text(value)})
        return picked

    def validate_field(
        self, run: InterviewSession, step: SAMInterviewSpecStep, words: str, value: Optional[JsonValue]
    ) -> InterviewValidation:
        """
        Call a field's ``validator.tool`` with its answer, and read what it said.

        :param run: The run.
        :param step: A field with a validator, whose answer passed its format's checks.
        :param words: The person's answer, as Smarter saves it.
        :param value: Its typed value, or None for a format without one.
        :returns: The validation, which is ``failed`` if the tool isn't offered, a Guardrail blocked the call, or its
            result can't be read.
        """
        validator = cast(SAMInterviewSpecValidator, step.validator)
        call_id = f"{VALIDATE_CALL_ID_PREFIX}{uuid4().hex[:12]}"
        arguments = validation_arguments(step, words, value)
        call = self.call_interview_tool(validator.tool, call_id, arguments, run.interview.name)
        if not call.offered:
            validation = failed(f"the LLMClient has no tool named {validator.tool}")
        elif call.blocked:
            validation = failed("a Guardrail blocked the call")
        elif call.error:
            validation = failed(f"the tool failed: {call.error}")
        else:
            validation = validation_of(step, call.result)
        if validation.status == "failed":
            logger.warning(
                "prompt %s: the validator of step %s failed: %s.",
                prompt_id(self.prompt),
                step.name,
                validation.reason,
            )
            self.append_interview_note(
                f"The validator {validator.tool} of step {step.name} failed: {validation.reason}. "
                "Smarter asks the step again."
            )
            return validation
        # the answer is the person's: the log names the step and the status, never the answer or the value.
        logger.info(
            "prompt %s: the validator of step %s said %s.", prompt_id(self.prompt), step.name, validation.status
        )
        self.append_interview_note(f"The validator {validator.tool} of step {step.name} said: {validation.status}.")
        return validation

    def call_interview_tool(
        self, tool: str, call_id: str, arguments: SmarterDictType, instructions: str
    ) -> InterviewToolCall:
        """
        Call one of the LLMClient's tools that the Interview names, as though the LLM had called it.

        The call joins the thread as the LLM's own would, so that its result answers it, and it takes the path of every
        tool call: the arguments Guardrails screen it, and the tool runs where the LLM's calls run.

        :param tool: The tool's name, as the manifest gives it: a plugin's, or an MCP or extension tool's own.
        :param call_id: The id of the call, which its result answers.
        :param arguments: The call's arguments, which the tool reads as JSON.
        :param instructions: The text that selects the plugins, e.g. the Interview's name.
        :returns: Whether the tool is offered, whether a Guardrail blocked the call, and its result.
        """
        function_name = self.interview_tool_function(tool, instructions)
        if function_name is None:
            return InterviewToolCall(offered=False)
        tool_call = ChatCompletionMessageToolCall(
            id=call_id,
            type="function",
            function=Function(name=function_name, arguments=json.dumps(arguments)),
        )
        message = ChatCompletionMessage(role="assistant", content=None, tool_calls=[tool_call])
        self.append_message(assistant_message_of(message))
        if self.serialized_tool_calls is None:
            self.serialized_tool_calls = []
        screened = self.screen_tool_call(tool_call)
        if screened is None:
            return InterviewToolCall(offered=True, blocked=True)
        # A tool call is charged the tokens of the model's response that made it. Smarter makes this one, without a
        # response, so it is charged no tokens. The counts so far are kept, and put back once the call is done.
        tokens_before = (self.prompt_tokens, self.completion_tokens, self.total_tokens)
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        try:
            self.process_tool_call(screened)
        except SmarterBudgetExceededError:
            # a budget that is used up stops the whole prompt, as it does for the LLM's own calls.
            raise
        except SmarterException as e:
            error = type(e).__name__
            # the message may hold the arguments, which hold the person's answer: the log names only the error's kind.
            logger.warning("prompt %s: the tool %s failed: %s.", prompt_id(self.prompt), function_name, error)
            # every tool call in the thread needs its result, or the provider refuses the next request.
            self.append_message(tool_result_message(f"The tool failed: {error}.", call_id, function_name))
            return InterviewToolCall(offered=True, error=error)
        finally:
            self.prompt_tokens, self.completion_tokens, self.total_tokens = tokens_before
        result = self.tool_result_of(call_id)
        return InterviewToolCall(offered=True, result=result)

    def interview_tool_function(self, tool: str, instructions: str) -> Optional[str]:
        """
        Return the function name of the LLMClient's tool that an Interview names.

        :param tool: The tool's name, as its users know it: a plugin's, or an MCP or extension tool's own.
        :param instructions: The text that selects the plugins, e.g. the Interview's name.
        :returns: The name that the tool is called by, or None if the LLMClient has no such tool.
        """
        if not self.resource_tools_offered:
            self.offer_resource_tools(instructions)
            self.resource_tools_offered = True
        for plugin in self.plugins or []:
            # a plugin is offered when its search terms match, which an Interview's words may not do.
            is_named_plugin = str(plugin.name) == tool
            if is_named_plugin and plugin.function_calling_identifier not in self.available_functions:
                self.handle_plugin_selected(plugin=plugin)
        for function_name in self.available_functions:
            if function_name == tool or self.tool_display_name(function_name) == tool:
                return function_name
        return None

    def tool_result_of(self, tool_call_id: str) -> str:
        """
        Return the result of a tool call, from the thread.

        :param tool_call_id: The call's id.
        :returns: The result, as the LLM reads it, or empty if the thread has none.
        """
        for message in reversed(self.messages or []):
            if tool_call_id_of(message) != tool_call_id:
                continue
            content = content_of(message)
            if isinstance(content, str):
                return content
            return json.dumps(content)
        return ""

    def sort_address(self, step: SAMInterviewSpecStep, words: str) -> Optional[InterviewAddress]:
        """
        Have the LLMClient's model sort an address into its parts.

        Its tokens are charged with Smarter's reply: see :attr:`interview_usage`.

        :param step: A field whose format is address.
        :param words: The person's answer, as Smarter saves it.
        :returns: The address, or None if the LLM's reply isn't one.
        """
        completions_kwargs: SmarterDictType = {
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: address_messages(step, words),
        }
        # the harness that this mixin is part of also sends requests with CompletionsMixin, which comes later in its
        # method resolution order: see OpenAICompatibleHarness. cast() says so to the type checker.
        harness = cast(CompletionsMixin, self)
        response = harness.create_completion(completions_kwargs)
        self.add_interview_usage(response.usage)
        reply = ""
        if response.choices:
            reply = response.choices[0].message.content or ""
        address = address_from(reply)
        tokens = 0
        if response.usage is not None:
            tokens = response.usage.total_tokens
        self.append_interview_note(sorted_address_note(step, address is not None, tokens))
        # the address is the person's: the log says only whether the LLM found one.
        logger.info(
            "prompt %s: the LLM sorted the address of step %s: found %s.",
            prompt_id(self.prompt),
            step.name,
            address is not None,
        )
        return address


def json_value(validation: InterviewValidation) -> JsonValue:
    """
    Return the value that a validator gave, as the run keeps it.

    :param validation: A valid validation with a value.
    :returns: An address's parts, or the text.
    """
    value = validation.value
    if isinstance(value, InterviewAddress):
        return value.model_dump(mode="json")
    return value


def save_field_value(run: InterviewSession, step: str, value: Optional[JsonValue]) -> None:
    """
    Keep the typed value of a run's field, or forget the one that an earlier answer to it had.

    :param run: The run.
    :param step: The field's name.
    :param value: The value, or None for an answer without one.
    """
    values = dict(run.values or {})
    if value is None and step not in values:
        return
    if value is None:
        values.pop(step)
    else:
        values[step] = value
    run.values = values
    run.save(update_fields=["values"])


__all__ = ["InterviewFieldsMixin", "InterviewToolCall", "json_value", "save_field_value", "words_as_saved"]
