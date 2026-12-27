"""
Run an LLMClient's guardrails on every text that enters or leaves a prompt, and charge their LLM calls.

A guardrail checks a text and may block it, or redact part of it, e.g. a credit card number, a prompt injection or a
topic that the LLMClient must not discuss. An LLMClient lists its guardrails in its manifest's ``spec.guardrails``,
and :class:`GuardrailsMixin` runs each one at the stages that it names:

- **input**: the person's message, before the LLM reads it (:meth:`GuardrailsMixin.handle_input_guardrails`). A
  blocked message is replaced in the history by :data:`~.const.BLOCKED_MESSAGE_PLACEHOLDER`, and the prompt is
  answered without the LLM. The input guardrails also check a fact that the LLM is about to save about the visitor
  (:meth:`GuardrailsMixin.handle_memory_guardrails`), and the text of an action, as a reply
  (:meth:`GuardrailsMixin.handle_action_guardrails`).
- **arguments**: the arguments that the LLM chose for a tool call, before the tool runs
  (:meth:`GuardrailsMixin.handle_arguments_guardrails`).
- **tool**: each tool's result, before the LLM reads it (:meth:`GuardrailsMixin.handle_tool_guardrails`).
- **output**: the LLM's final answer, before the person reads it (:meth:`GuardrailsMixin.handle_output_guardrails`).

A stage that blocked or changed something adds a Smarter message that says so, which the chat displays. Some
guardrails ask an LLM themselves, e.g. an LLM judge: those calls are journaled and charged to the prompt
(:meth:`GuardrailsMixin.charged_guardrail_calls`). The guardrails themselves are in
:mod:`smarter.apps.backoffice.guardrail`.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Optional

from openai.types.chat import ChatCompletionToolMessageParam
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.guardrail.services import (
    GuardrailBlockedError,
    GuardrailPipeline,
    GuardrailStage,
    PipelineDisposition,
    PipelineResult,
)
from smarter.apps.backoffice.guardrail.services.charges import charge_guardrail_usage
from smarter.apps.backoffice.guardrail.services.strategies.clients import metered_usage
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
    with_content,
)
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, content_texts, reply, user_message
from smarter.lib.typing import SmarterDictType

from . import (
    SmarterHarnessBase,
)
from .const import (
    BLOCKED_MESSAGE_PLACEHOLDER,
    BLOCKED_TOOL_RESULT_PLACEHOLDER,
    should_log,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class GuardrailsMixin(SmarterHarnessBase):
    """
    Run the LLMClient's guardrails at each point where text enters or leaves the LLM.

    The guardrails are those listed in the LLMClient manifest's ``spec.guardrails``. They screen:

    - the user's message, in :meth:`handle_input_guardrails`;
    - the arguments of each tool call, in :meth:`handle_arguments_guardrails`;
    - the result of each tool, in :meth:`handle_tool_guardrails`;
    - the LLM's final reply, in :meth:`handle_output_guardrails`.
    """

    guardrail_pipeline: Optional[GuardrailPipeline] = None
    """The LLMClient's guardrail pipeline for the current prompt, if it has Guardrails.

    See :meth:`handle_input_guardrails`.
    """

    def append_guardrail_message(self, stage: str, result: PipelineResult) -> None:
        """
        Append a Smarter message that summarizes what the guardrails of a stage did, if anything.

        Nothing is appended when no guardrail triggered and none failed to run.

        :param stage: The guardrail stage, e.g. ``input`` or ``output``, used in the message text.
        :param result: The pipeline result whose disposition, triggered findings and failed
            outcomes are summarized.
        """
        triggered = [finding.guardrail_name for finding in result.triggered_findings]
        failed = [outcome.guardrail_name for outcome in result.outcomes if outcome.error]
        if not triggered and not failed:
            return
        content = f"Smarter {stage} guardrails: {result.disposition.value}."
        if triggered:
            content += f" Triggered: {', '.join(sorted(set(triggered)))}."
        if failed:
            content += f" Failed to run: {', '.join(sorted(set(failed)))}."
        self.append_note(content)

    @contextmanager
    def charged_guardrail_calls(self, llmclient_locator: str) -> Generator[None]:
        """
        Journal and charge the guardrails' LLM calls that are made inside the ``with`` block, e.g. an LLM judge's.

        Each is charged to its Guardrail, the Provider that it called, the LLMClient, and the user, the account and the
        Smarter API key that a completion of the prompt is charged to. See
        :mod:`smarter.apps.backoffice.guardrail.services.charges`. They are charged even when a guardrail blocks the
        prompt.

        :param llmclient_locator: The LLMClient's record locator.
        :yields: Nothing.
        """
        with metered_usage() as meter:
            try:
                yield
            finally:
                billed_user_profile = self.billed_user_profile
                if isinstance(billed_user_profile, UserProfile):
                    charge_guardrail_usage(meter, billed_user_profile, llmclient_locator, self._smarter_api_key)

    def load_guardrails(self) -> None:
        """Load the guardrails of the prompt's LLMClient, those listed in its manifest's ``spec.guardrails``."""
        self.guardrail_pipeline = None
        prompt = self.prompt
        if not isinstance(prompt, Prompt) or prompt.llmclient is None:
            return
        pipeline = GuardrailPipeline.for_llmclient(prompt.llmclient, session_key=prompt.session_key)
        if pipeline.guardrails:
            self.guardrail_pipeline = pipeline

    def handle_input_guardrails(self) -> None:
        """
        Run the LLMClient's input guardrails on the user's message.

        The guardrails are those listed in the LLMClient manifest's ``spec.guardrails``. If
        they redact or transform the user's message, the message is replaced, so that the LLM,
        the plugins and the persisted history see the changed message.

        :raises GuardrailBlockedError: If a guardrail blocks the user's message.
        """
        self.load_guardrails()
        pipeline = self.guardrail_pipeline
        messages = self.messages
        if pipeline is None or not isinstance(messages, list):
            return
        llmclient_locator = ""
        if pipeline.llmclient is not None:
            llmclient_locator = pipeline.llmclient.record_locator
        with self.charged_guardrail_calls(llmclient_locator):
            result = pipeline.run_pre(messages)
        if result.disposition in (PipelineDisposition.REDACTED, PipelineDisposition.TRANSFORMED):
            messages = result.messages()
            self.messages = messages
            self._set_input_text_from_last_user_message(messages)
        if result.blocked:
            self._replace_blocked_user_message(messages)
        self.append_guardrail_message("input", result)
        if result.blocked:
            raise GuardrailBlockedError(result.fallback_message or "", None)

    def _set_input_text(self, text: str) -> None:
        """
        Set the prompt's input text, and the request meta data's copy of it, if the meta data has one.

        :param text: The input text.
        """
        self.input_text = text
        if isinstance(self.request_meta_data, dict) and "input_text" in self.request_meta_data:
            self.request_meta_data["input_text"] = text

    def _set_input_text_from_last_user_message(self, messages: list[SmarterThreadMessage]) -> None:
        """
        Set the prompt's input text to the last user message's, after the input guardrails changed it.

        Of a message with attached files, the first text is what the person wrote.

        :param messages: The conversation's messages, as the guardrails returned them.
        """
        for message in reversed(messages):
            if role_of(message) == OpenAIMessageKeys.USER_MESSAGE_KEY:
                content = content_of(message)
                texts = content_texts(content)
                if texts:
                    self._set_input_text(texts[0])
                break

    def _replace_blocked_user_message(self, messages: list[SmarterThreadMessage]) -> None:
        """
        Replace the last user message, which an input guardrail blocked, and the input text, with a placeholder.

        The blocked message is replaced in the conversation's history, so that it is not sent to the LLM with
        the history of the conversation's later prompts.

        :param messages: The conversation's messages, changed in place.
        """
        # range(len(messages) - 1, -1, -1) counts down from the last message's index to 0, the first's.
        for i in range(len(messages) - 1, -1, -1):
            if role_of(messages[i]) == OpenAIMessageKeys.USER_MESSAGE_KEY:
                messages[i] = with_content(messages[i], BLOCKED_MESSAGE_PLACEHOLDER)
                break
        self._set_input_text(BLOCKED_MESSAGE_PLACEHOLDER)

    def handle_memory_guardrails(self, fact: str) -> Optional[str]:
        """
        Run the LLMClient's input guardrails on a fact that the LLM is about to save about the visitor.

        A saved fact is read in each of the visitor's later prompts, so it is screened as the input that it will
        become, by the same guardrails as a user's message. See :mod:`smarter.apps.backoffice.visitor.memories.toolkit`.

        :param fact: The fact.
        :returns: The fact to save, redacted or transformed if a guardrail changed it, or None if a guardrail blocked
            it.
        """
        pipeline = self.guardrail_pipeline
        if pipeline is None:
            return fact
        llmclient_locator = ""
        if pipeline.llmclient is not None:
            llmclient_locator = pipeline.llmclient.record_locator
        with self.charged_guardrail_calls(llmclient_locator):
            result = pipeline.run_pre([user_message(fact)])
        self.append_guardrail_message("memory", result)
        if result.blocked:
            logger.info("an input guardrail blocked a fact that the LLM was saving.")
            return None
        if result.disposition not in (PipelineDisposition.REDACTED, PipelineDisposition.TRANSFORMED):
            return fact
        screened_messages = result.messages()
        screened = content_of(screened_messages[-1])
        if not isinstance(screened, str):
            return fact
        return screened

    def handle_action_guardrails(self, text: str) -> Optional[str]:
        """
        Run the LLMClient's output guardrails on text that the LLM wrote for an action, e.g. an email's subject or body.

        An action sends what the LLM wrote to people outside the chat, so its text is screened as the reply that it
        is, by the same guardrails as the LLM's answer. See :mod:`smarter.apps.backoffice.llmtool.actions.toolkit`.

        :param text: The text.
        :returns: The text to send, redacted or transformed if a guardrail changed it, or None if a guardrail blocked
            it.
        """
        pipeline = self.guardrail_pipeline
        if pipeline is None or not pipeline.guardrails_for(GuardrailStage.POST):
            return text
        llmclient_locator = ""
        if pipeline.llmclient is not None:
            llmclient_locator = pipeline.llmclient.record_locator
        with self.charged_guardrail_calls(llmclient_locator):
            result = pipeline.run_post(reply([text]))
        self.append_guardrail_message("action", result)
        if result.blocked:
            logger.info("an output guardrail blocked the text of an action.")
            return None
        if result.disposition not in (PipelineDisposition.REDACTED, PipelineDisposition.TRANSFORMED):
            return text
        screened_completion = result.completion()
        screened = screened_completion.choices[0].message.content
        if screened is None:
            return text
        return screened

    def handle_arguments_guardrails(self, tool_name: str, arguments: SmarterDictType) -> Optional[SmarterDictType]:
        """
        Run the LLMClient's arguments guardrails on the arguments that the LLM chose for a tool call, before it runs.

        An instruction injected into the conversation, e.g. by a web page or a tool's result, can tell the LLM to
        put a secret or someone's personal data into a call's arguments, and so send it to an MCP server, an api or a
        database. The guardrails whose stage is ``arguments`` screen each string in the arguments here. ``all``
        doesn't include them.

        :param tool_name: The tool's name, as the user sees it, for the log.
        :param arguments: The call's arguments, as JSON.
        :returns: The arguments to call the tool with, redacted or transformed if a guardrail changed them, or None if
            a guardrail blocked the call.
        """
        pipeline = self.guardrail_pipeline
        if pipeline is None or not pipeline.guardrails_for(GuardrailStage.ARGUMENTS):
            return arguments
        llmclient_locator = ""
        if pipeline.llmclient is not None:
            llmclient_locator = pipeline.llmclient.record_locator
        with self.charged_guardrail_calls(llmclient_locator):
            result = pipeline.run_arguments(arguments)
        self.append_guardrail_message("arguments", result)
        if result.blocked:
            logger.info("an arguments guardrail blocked a call of %s.", tool_name)
            return None
        if result.disposition in (PipelineDisposition.REDACTED, PipelineDisposition.TRANSFORMED):
            screened = result.arguments()
            return screened
        return arguments

    def handle_tool_guardrails(self, tool_name: str, message: ChatCompletionToolMessageParam) -> str:
        """
        Run the LLMClient's tool guardrails on a tool's result, before it is added to the conversation.

        What a tool returns, e.g. an MCP server's answer or a web page that a plugin fetched, is written by someone
        other than the user, and may carry instructions meant for the LLM. The guardrails whose stage is ``tool`` or
        ``all`` screen it here, so that the LLM never reads what they block or redact.

        :param tool_name: The tool's name, as the user sees it, for the log.
        :param message: The tool message, whose content is the tool's result, as the text that the LLM would read.
        :returns: The text to add to the conversation: the result, the result redacted or transformed, or, if a
            guardrail blocked it, :data:`~.const.BLOCKED_TOOL_RESULT_PLACEHOLDER`, which tells the LLM that it was
            withheld.
        """
        content = content_text(message[OpenAIMessageKeys.MESSAGE_CONTENT_KEY])
        pipeline = self.guardrail_pipeline
        if pipeline is None or not pipeline.guardrails_for(GuardrailStage.TOOL):
            return content
        llmclient_locator = ""
        if pipeline.llmclient is not None:
            llmclient_locator = pipeline.llmclient.record_locator
        with self.charged_guardrail_calls(llmclient_locator):
            result = pipeline.run_tool(message)
        self.append_guardrail_message("tool", result)
        if result.blocked:
            logger.info("a tool guardrail blocked the result of %s.", tool_name)
            return BLOCKED_TOOL_RESULT_PLACEHOLDER
        if result.disposition in (PipelineDisposition.REDACTED, PipelineDisposition.TRANSFORMED):
            screened_message = result.tool_message()
            screened = content_text(screened_message[OpenAIMessageKeys.MESSAGE_CONTENT_KEY])
            return screened
        return content

    def handle_output_guardrails(self, response: ChatCompletion) -> ChatCompletion:
        """
        Run the LLMClient's output guardrails on the LLM's final reply.

        :param response: The LLM's final response.
        :returns: The response, with its reply redacted or transformed, or replaced with the
            guardrail's message if a guardrail blocks it.
        """
        if self.guardrail_pipeline is None or not self.guardrail_pipeline.guardrails_for(GuardrailStage.POST):
            return response
        llmclient_locator = ""
        if self.guardrail_pipeline.llmclient is not None:
            llmclient_locator = self.guardrail_pipeline.llmclient.record_locator
        with self.charged_guardrail_calls(llmclient_locator):
            result = self.guardrail_pipeline.run_post(response)
        self.append_guardrail_message("output", result)
        if result.blocked:
            # the reply is replaced with the guardrail's message, as one choice that a content filter stopped.
            first_choice = response.choices[0]
            message = first_choice.message.model_copy(
                update={"content": result.fallback_message, "refusal": None, "tool_calls": None}
            )
            choice = first_choice.model_copy(update={"message": message, "finish_reason": "content_filter"})
            blocked_response = response.model_copy(update={"choices": [choice]})
            return blocked_response
        if result.disposition in (PipelineDisposition.REDACTED, PipelineDisposition.TRANSFORMED):
            return result.completion()
        return response
