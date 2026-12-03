"""Run an LLMClient's input and output guardrails on a prompt."""

from typing import Optional

from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.guardrail.services import (
    GuardrailBlockedError,
    GuardrailPipeline,
    GuardrailStage,
    PipelineDisposition,
    PipelineResult,
)
from smarter.apps.prompt.models import Prompt
from smarter.apps.provider.services.text_completion.const import OpenAIMessageKeys
from smarter.apps.provider.services.text_completion.lib.chat_provider_base import (
    SmarterChatProviderBase,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.const import (
    BLOCKED_MESSAGE_PLACEHOLDER,
    should_log,
)
from smarter.lib import json, logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)


class GuardrailsMixin(SmarterChatProviderBase):
    """
    Run the LLMClient's guardrails on the user's message and on the LLM's final reply.

    The guardrails are those listed in the LLMClient manifest's ``spec.guardrails``. See
    :meth:`handle_input_guardrails` and :meth:`handle_output_guardrails`.
    """

    guardrail_pipeline: Optional[GuardrailPipeline] = None
    """The MCP tools of the current prompt.

    See :meth:`handle_mcp_clients`.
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
        self.append_message(role=OpenAIMessageKeys.SMARTER_MESSAGE_KEY, content=content)

    def handle_input_guardrails(self) -> None:
        """
        Run the LLMClient's input guardrails on the user's message.

        The guardrails are those listed in the LLMClient manifest's ``spec.guardrails``. If
        they redact or transform the user's message, the message is replaced, so that the LLM,
        the plugins and the persisted history see the changed message.

        :raises GuardrailBlockedError: If a guardrail blocks the user's message.
        """
        self.guardrail_pipeline = None
        llmclient = self.prompt.llmclient if isinstance(self.prompt, Prompt) else None
        messages = self.messages
        if llmclient is None or not isinstance(messages, list):
            return
        pipeline = GuardrailPipeline.for_llmclient(llmclient, session_key=self.prompt.session_key)  # type: ignore[union-attr]
        if not pipeline.guardrails:
            return
        self.guardrail_pipeline = pipeline
        result = pipeline.run_pre({"messages": messages})
        if result.disposition in (PipelineDisposition.REDACTED, PipelineDisposition.TRANSFORMED):
            messages = result.payload["messages"]
            self.messages = messages
            for message in reversed(messages):
                if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.USER_MESSAGE_KEY:
                    content = message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY)
                    if isinstance(content, str):
                        self.input_text = content
                        if isinstance(self.request_meta_data, dict) and "input_text" in self.request_meta_data:
                            self.request_meta_data["input_text"] = content
                    break
        if result.blocked:
            # the blocked message is replaced in the conversation's history, so that it is
            # not sent to the LLM with the history of the conversation's later prompts.
            for message in reversed(messages):
                if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.USER_MESSAGE_KEY:
                    message[OpenAIMessageKeys.MESSAGE_CONTENT_KEY] = BLOCKED_MESSAGE_PLACEHOLDER
                    break
            self.input_text = BLOCKED_MESSAGE_PLACEHOLDER
            if isinstance(self.request_meta_data, dict) and "input_text" in self.request_meta_data:
                self.request_meta_data["input_text"] = BLOCKED_MESSAGE_PLACEHOLDER
        self.append_guardrail_message("input", result)
        if result.blocked:
            raise GuardrailBlockedError(result.fallback_message or "", None)

    def handle_output_guardrails(self, response: ChatCompletion) -> ChatCompletion:
        """
        Run the LLMClient's output guardrails on the LLM's final reply.

        :param response: The LLM's final response.
        :returns: The response, with its reply redacted or transformed, or replaced with the
            guardrail's message if a guardrail blocks it.
        """
        if self.guardrail_pipeline is None or not self.guardrail_pipeline.guardrails_for(GuardrailStage.POST):
            return response
        payload = json.loads(response.model_dump_json())
        result = self.guardrail_pipeline.run_post(payload)
        self.append_guardrail_message("output", result)
        if result.blocked:
            payload["choices"] = payload["choices"][:1]
            message = payload["choices"][0]["message"]
            message.update({"content": result.fallback_message, "refusal": None, "tool_calls": None})
            payload["choices"][0]["finish_reason"] = "content_filter"
            return ChatCompletion.model_validate(payload)
        if result.disposition in (PipelineDisposition.REDACTED, PipelineDisposition.TRANSFORMED):
            return ChatCompletion.model_validate(result.payload)
        return response
