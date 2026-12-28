"""
The prompt's final response, as the chat api returns it, and the request body that the workbench downloads.

:meth:`RequestResponseMixin.provider_request` returns the whole request body, in the Provider's own api format
(:meth:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderApi.request_body`), which the
workbench lets the prompt engineer download.
"""

from typing import Optional, Union

from pydantic import TypeAdapter

from smarter.apps.backoffice.harness.base.const import (
    OPENAI_TOOL_CHOICE,
    should_log,
)
from smarter.apps.backoffice.harness.base.messages import (
    provider_messages,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiAnthropicRequest,
    PromptChatApiExperimentVariant,
    PromptChatApiProviderRequest,
    PromptChatApiProviderRequestBody,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    displayed,
)
from smarter.common.exceptions import (
    SmarterValueError,
)
from smarter.lib import json, logging
from smarter.lib.openai.model_quirks import apply_model_quirks
from smarter.lib.typing import SmarterDictType

from .responses import (
    ResponsesMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


PROVIDER_REQUEST_BODY: TypeAdapter[Union[PromptChatApiProviderRequest, PromptChatApiAnthropicRequest]] = TypeAdapter(
    PromptChatApiProviderRequestBody
)
"""Validates a provider request body as the contract's model of its api: OpenAI's Chat Completions or Anthropic's Messages."""


class RequestResponseMixin(ResponsesMixin):
    """
    Prepare each request of a prompt, and charge, record and format the LLM's responses.

    The last of the chain: see :mod:`~.request_response`.
    """

    def experiment_variant(self, response: SmarterDictType) -> Optional[PromptChatApiExperimentVariant]:
        """
        Return the variant of the LLMClient's A/B test that answered, for the journal.

        :param response: The prompt's final response, as a dict.
        :returns: The variant that answers the session in a split test, or that wrote the second answer of a
            side-by-side pair, with its model and temperature, or None for a prompt that no variant answered.
        """
        side_by_side: Optional[PromptChatApiExperimentVariant] = getattr(self, "side_by_side", None)
        if side_by_side is not None:
            return side_by_side
        settings = getattr(self, "session_settings", None)
        variant = settings.variant if settings is not None else None
        if variant is None:
            return None
        model = response.get(_InternalKeys.MODEL_KEY)
        if not isinstance(model, str):
            model = None
        experiment_variant = PromptChatApiExperimentVariant(
            experiment=variant.experiment,
            variant=variant.variant,
            model=model,
            temperature=self.temperature,
        )
        return experiment_variant

    def handle_completion(self) -> SmarterDictType:
        """
        Return the prompt's final response, as the chat api sends it to the client.

        It is the LLM's last response, as a dictionary, with two additions: ``metadata``, the tool calls and the
        request's settings, and ``smarter``, what Smarter Chat needs to display the prompt, e.g. the new messages, the
        plugins and the tools. If the prompt paused, ``smarter`` also holds the tool call or the question that waits for
        the person.

        :returns: The response.
        :raises SmarterValueError: If the prompt has no response.
        """
        logger.debug("called")
        if not isinstance(self.second_iteration, dict):
            raise SmarterValueError(
                f"{self.formatted_class_name}: second_iteration must be a dictionary, got {type(self.second_iteration)}"
            )
        response = self.second_iteration.get(_InternalKeys.RESPONSE_KEY) or self.first_iteration.get(
            _InternalKeys.RESPONSE_KEY
        )
        if not isinstance(response, dict):
            raise SmarterValueError(f"{self.formatted_class_name}: response must be a dictionary, got {type(response)}")
        response["metadata"] = {"tool_calls": self.serialized_tool_calls, **self.request_meta_data}

        smarter_message: SmarterDictType = {
            "first_iteration": json.loads(json.dumps(self.first_iteration)),
            "second_iteration": json.loads(json.dumps(self.second_iteration)),
            _InternalKeys.PLUGINS_KEY: [plugin.name for plugin in self.plugins or []],
            _InternalKeys.MESSAGES_KEY: [displayed(message) for message in self.new_messages],
        }
        if self.tools:
            smarter_message[_InternalKeys.TOOLS_KEY] = [tool["function"]["name"] for tool in self.tools]
        if self.confirmation is not None:
            # the prompt paused for the user to allow or deny a tool call.
            smarter_message[_InternalKeys.CONFIRMATION_KEY] = self.confirmation.model_dump(mode="json")
        if self.content_choice is not None:
            # the prompt paused for the user to answer a question.
            smarter_message[_InternalKeys.SMARTER_CONTENT_CHOICE_KEY] = self.content_choice.model_dump(mode="json")
        interview_progress = getattr(self, "interview_progress", None)
        if interview_progress is not None:
            # how far the person is through the LLMClient's Interview.
            smarter_message[_InternalKeys.SMARTER_INTERVIEW_KEY] = interview_progress.model_dump(mode="json")
        experiment_variant = self.experiment_variant(response)
        if experiment_variant is not None:
            # which variant of the LLMClient's A/B test answered, so that the journal records which settings wrote
            # each answer.
            smarter_message[_InternalKeys.SMARTER_EXPERIMENT_KEY] = experiment_variant.model_dump(mode="json")
        if self.prompting_user_profile is not None:
            # the workbench's Smarter Chat saves the conversation, as a JSON file, as the request that Smarter
            # sends to the LLM provider.
            provider_request = self.provider_request()
            smarter_message[_InternalKeys.SMARTER_PROVIDER_REQUEST_KEY] = provider_request.model_dump(
                mode="json", exclude_none=True
            )
        response[_InternalKeys.SMARTER_RESPONSE_KEY] = smarter_message
        return response

    def provider_request(self) -> Union[PromptChatApiProviderRequest, PromptChatApiAnthropicRequest]:
        """
        Return the conversation as the request body that Smarter sends to the LLM provider.

        Its messages are the whole conversation, including the latest answer, as
        :func:`~smarter.apps.backoffice.harness.base.messages.provider_messages` sends them: without Smarter's own
        messages and fields. Its model, temperature, token limit, reasoning effort and tools are the prompt's, and the
        model's quirks apply, as they do to every request that Smarter sends. See
        :func:`~smarter.lib.openai.model_quirks.apply_model_quirks`. The Provider's api gives the body in its own
        format: see
        :meth:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderApi.request_body`.

        :returns: The request body: a :class:`PromptChatApiProviderRequest` for OpenAI's api, or a
            :class:`PromptChatApiAnthropicRequest` for Anthropic's.
        """
        thread = self.messages or []
        body: SmarterDictType = {
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: provider_messages(thread, max_characters=self.history_character_limit()),
            _InternalKeys.TEMPERATURE_KEY: self.temperature,
            _InternalKeys.MAX_COMPLETION_TOKENS_KEY: self.max_completion_tokens,
        }
        if self.reasoning_effort:
            body[_InternalKeys.REASONING_EFFORT_KEY] = self.reasoning_effort
        if self.tools:
            body[_InternalKeys.TOOLS_KEY] = self.tools
            body[_InternalKeys.TOOL_CHOICE] = OPENAI_TOOL_CHOICE
        apply_model_quirks(body, self.model)
        # the body in the Provider's own api, which is what Smarter sends it (ADR-045, rule 6).
        provider_body = self.provider_api.request_body(body)
        provider_request = PROVIDER_REQUEST_BODY.validate_python(provider_body)
        return provider_request


__all__ = ["RequestResponseMixin"]
