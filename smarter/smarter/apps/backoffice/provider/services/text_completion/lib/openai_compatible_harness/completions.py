"""Send requests to v1/chat/completions, and learn from the model's rejections what it accepts."""

from typing import Optional

import openai
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.prompt.content_choices import CONTENT_CHOICE_FUNCTIONS
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.const import (
    MAX_REQUEST_ATTEMPTS,
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.model_warnings import (
    ModelWarningsMixin,
)
from smarter.lib import logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper
from smarter.lib.openai.model_quirks import (
    DEFAULT_TEMPERATURE_ONLY_MODELS,
    REASONING_EFFORT_NONE,
    SUPPORTED_REASONING_EFFORTS,
    TOOLS_REJECT_REASONING_EFFORT_MODELS,
    TOOLS_REQUIRE_NO_REASONING_MODELS,
    TOOLS_UNSUPPORTED_MODELS,
    apply_model_quirks,
    rejected_parameter,
    rejects_tools_at_reasoning_effort,
    supported_reasoning_efforts,
)
from smarter.lib.typing import SmarterDictType

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)


class CompletionsMixin(ModelWarningsMixin):
    """
    Send each request of a prompt to v1/chat/completions, changed to what its model accepts.

    The rules that are known before a request is sent are applied by
    :func:`~smarter.lib.openai.model_quirks.apply_model_quirks`. What a model's rejection teaches is
    remembered, and the request is sent again. See :meth:`create_completion` and
    :meth:`create_first_completion`.
    """

    def create_completion(self, completions_kwargs: SmarterDictType, none_is_for_tools: bool = False) -> ChatCompletion:
        """
        Send one request to v1/chat/completions, changed to what its model accepts.

        Every request of a prompt goes through here. The rules that are known before the request
        is sent are applied by :func:`~smarter.lib.openai.model_quirks.apply_model_quirks`. When
        the model rejects the request anyway, what the rejection teaches is remembered, and the
        request is sent again, at most :data:`MAX_REQUEST_ATTEMPTS` times in all:

        - a rejected temperature is left out, and, when the request omitted reasoning_effort, the
          model is added to :data:`DEFAULT_TEMPERATURE_ONLY_MODELS`.
        - a rejected reasoning_effort value records the values that the model supports, from the
          vendor's message, in :data:`SUPPORTED_REASONING_EFFORTS`, so that it is left out. The
          request's own temperature is put back, since it may be accepted without the effort.

        When the request is accepted, the smarter messages of sandbox mode warn about the
        LLMClient's settings that it left out. See :meth:`warn_about_llmclient_settings`.

        :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
            It is changed in place to what was sent.
        :param none_is_for_tools: Whether the request's reasoning_effort 'none' is there so that the
            model accepts its tools, as :meth:`retry_with_no_reasoning` sets it. If the model rejects
            it, the request is not sent again: the model can't use tools, and the caller sends it
            without them.
        :returns: The LLM's response.
        :rtype: ChatCompletion
        :raises openai.APIStatusError: When the provider rejects the request for another reason,
            e.g. its tools, which :meth:`create_first_completion` handles.
        """
        requested_temperature = completions_kwargs.get(_InternalKeys.TEMPERATURE_KEY)
        attempts = 0
        while True:
            attempts += 1
            apply_model_quirks(completions_kwargs, self.model)
            try:
                response = openai.chat.completions.create(**completions_kwargs)  # type: ignore[call-arg]
            except openai.BadRequestError as e:
                if attempts >= MAX_REQUEST_ATTEMPTS:
                    raise
                learned = self.learn_from_rejection(e, completions_kwargs, requested_temperature, none_is_for_tools)
                if not learned:
                    raise
                continue
            self.warn_about_llmclient_settings(completions_kwargs)
            return response

    def learn_from_rejection(
        self,
        error: openai.BadRequestError,
        completions_kwargs: SmarterDictType,
        requested_temperature: Optional[float],
        none_is_for_tools: bool = False,
    ) -> bool:
        """
        Remember what a rejected request teaches about its model, and change the request to be sent again.

        :param error: The vendor's rejection.
        :param completions_kwargs: The rejected request, changed in place.
        :param requested_temperature: The request's temperature before any was left out.
        :param none_is_for_tools: Whether the request's reasoning_effort 'none' is there for its tools.
        :returns: Whether the request may be sent again. False when the rejection is about something
            else, or about the tools, which :meth:`create_first_completion` handles.
        :rtype: bool
        """
        model = str(self.model)
        parameter = rejected_parameter(error)
        sends_temperature = _InternalKeys.TEMPERATURE_KEY in completions_kwargs
        if parameter == _InternalKeys.TEMPERATURE_KEY and sends_temperature:
            base_logger.warning(
                "model %s rejected temperature=%s. Retrying with its default temperature.",
                model,
                completions_kwargs[_InternalKeys.TEMPERATURE_KEY],
            )
            if _InternalKeys.REASONING_EFFORT_KEY not in completions_kwargs:
                DEFAULT_TEMPERATURE_ONLY_MODELS.add(model)
            completions_kwargs.pop(_InternalKeys.TEMPERATURE_KEY)
            return True

        if parameter != _InternalKeys.REASONING_EFFORT_KEY:
            return False
        reasoning_effort = completions_kwargs.get(_InternalKeys.REASONING_EFFORT_KEY)
        if reasoning_effort is None:
            return False
        supported = supported_reasoning_efforts(error)
        if supported is None:
            return False
        base_logger.warning(
            "model %s rejected reasoning_effort=%s. It supports: %s.",
            model,
            reasoning_effort,
            supported,
        )
        SUPPORTED_REASONING_EFFORTS[model] = supported
        if reasoning_effort == REASONING_EFFORT_NONE and none_is_for_tools:
            # the model can't use tools here: create_first_completion() sends it without them.
            return False
        if requested_temperature is not None:
            completions_kwargs[_InternalKeys.TEMPERATURE_KEY] = requested_temperature
        return True

    def create_first_completion(self, completions_kwargs: SmarterDictType) -> ChatCompletion:
        """
        Send a request that offers the LLM its tools: the first, and the later rounds of tool calls.

        Some reasoning models reject function tools on v1/chat/completions unless reasoning_effort
        is 'none'. Requests with tools set reasoning_effort to 'none' for the models in
        :data:`TOOLS_REQUIRE_NO_REASONING_MODELS`, and, when the LLMClient sets another effort, for
        the models in :data:`TOOLS_REJECT_REASONING_EFFORT_MODELS`. If another model rejects the
        request's tools at its effort, it is retried with reasoning_effort 'none', and the model is
        added to one of these sets when the retry succeeds.

        Other models can't use function tools on v1/chat/completions at all: reasoning models that
        don't support 'none', e.g. gpt-6.1-sol, and the search models. Requests to the models in
        :data:`TOOLS_UNSUPPORTED_MODELS` are sent without their tools, so that the LLM still
        answers, and a smarter message names the tools that were left out. A model that rejects
        'none' with tools, or rejects tools altogether, is added to that set and the request is
        sent once more without its tools, at the LLMClient's own reasoning effort.

        Other providers, and self-hosted models, reject tools with errors of their own. If the request's only tools are
        those with which the LLM asks questions, which Smarter adds by itself, it is sent once more without them. See
        :meth:`retry_without_questions`.

        Each request is sent with :meth:`create_completion`.

        :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
        :returns: The LLM's response.
        :rtype: ChatCompletion
        :raises openai.APIStatusError: When the provider rejects the request for another reason.
        """
        offered_tools = completions_kwargs.get(_InternalKeys.TOOLS_KEY) or []
        # a preview: create_completion() applies the quirks itself, once it has kept the request's temperature.
        preview = apply_model_quirks(dict(completions_kwargs), self.model)
        sends_tools = bool(preview.get(_InternalKeys.TOOLS_KEY))
        if offered_tools and not sends_tools:
            self.append_message_tools_unsupported(offered_tools)
            return self.create_completion(completions_kwargs)

        try:
            return self.create_completion(completions_kwargs)
        except (openai.BadRequestError, openai.NotFoundError) as e:
            if not sends_tools:
                raise
            parameter = rejected_parameter(e)
            if parameter == _InternalKeys.TOOLS_KEY:
                return self.retry_without_tools(completions_kwargs, offered_tools)
            if parameter != _InternalKeys.REASONING_EFFORT_KEY:
                if self.offers_questions_alone(offered_tools):
                    return self.retry_without_questions(completions_kwargs)
                raise
            reasoning_effort = completions_kwargs.get(_InternalKeys.REASONING_EFFORT_KEY)
            if reasoning_effort == REASONING_EFFORT_NONE:
                return self.retry_without_tools(completions_kwargs, offered_tools)
            if not rejects_tools_at_reasoning_effort(e):
                raise
            return self.retry_with_no_reasoning(completions_kwargs, offered_tools, reasoning_effort)

    def offers_questions_alone(self, offered_tools: list[SmarterDictType]) -> bool:
        """
        Return whether a request's only tools are those with which the LLM asks the person a question.

        :param offered_tools: The request's tools.
        :returns: True if the LLMClient itself has no tools in the request.
        """
        for tool in offered_tools:
            function = tool.get("function") or {}
            if function.get("name") not in CONTENT_CHOICE_FUNCTIONS:
                return False
        return True

    def retry_without_questions(self, completions_kwargs: SmarterDictType) -> ChatCompletion:
        """
        Send a rejected request again without the question tools, so that they never break an LLMClient.

        If the model accepts it, the tools were the reason, and the model is added to
        :data:`TOOLS_UNSUPPORTED_MODELS`, so that it isn't offered them again.

        :param completions_kwargs: The rejected request. Its tools are removed from it.
        :returns: The LLM's response.
        :raises openai.APIStatusError: When the provider rejects the request for another reason.
        """
        completions_kwargs.pop(_InternalKeys.TOOLS_KEY, None)
        completions_kwargs.pop(_InternalKeys.TOOL_CHOICE, None)
        response = self.create_completion(completions_kwargs)
        base_logger.warning("model %s rejected the tools with which it asks questions.", self.model)
        TOOLS_UNSUPPORTED_MODELS.add(str(self.model))
        return response

    def retry_with_no_reasoning(
        self,
        completions_kwargs: SmarterDictType,
        offered_tools: list[SmarterDictType],
        rejected_effort: Optional[str],
    ) -> ChatCompletion:
        """
        Send a request with tools again, with reasoning_effort 'none', after the model rejected its tools at another effort.

        When the retry succeeds, the model is added to :data:`TOOLS_REQUIRE_NO_REASONING_MODELS`
        if it rejected its tools at its default effort, or to
        :data:`TOOLS_REJECT_REASONING_EFFORT_MODELS` if at the LLMClient's. When the model doesn't
        support 'none', the request is sent without its tools, by :meth:`retry_without_tools`.

        :param completions_kwargs: The rejected request. reasoning_effort is set in it.
        :param offered_tools: The request's tools.
        :param rejected_effort: The reasoning_effort that the model rejected tools at, or None for its default.
        :returns: The LLM's response.
        :rtype: ChatCompletion
        :raises openai.BadRequestError: When the provider rejects the retry for another reason.
        """
        model = str(self.model)
        supported = SUPPORTED_REASONING_EFFORTS.get(model)
        if supported is not None and REASONING_EFFORT_NONE not in supported:
            return self.retry_without_tools(completions_kwargs, offered_tools)
        base_logger.warning(
            "model %s rejected function tools at reasoning_effort=%s. Retrying with reasoning_effort='%s'.",
            model,
            rejected_effort,
            REASONING_EFFORT_NONE,
        )
        completions_kwargs[_InternalKeys.REASONING_EFFORT_KEY] = REASONING_EFFORT_NONE
        try:
            response = self.create_completion(completions_kwargs, none_is_for_tools=True)
        except openai.BadRequestError as e:
            if rejected_parameter(e) != _InternalKeys.REASONING_EFFORT_KEY:
                raise
            return self.retry_without_tools(completions_kwargs, offered_tools)
        if rejected_effort is None:
            TOOLS_REQUIRE_NO_REASONING_MODELS.add(model)
        else:
            TOOLS_REJECT_REASONING_EFFORT_MODELS.add(model)
        return response

    def retry_without_tools(
        self, completions_kwargs: SmarterDictType, offered_tools: list[SmarterDictType]
    ) -> ChatCompletion:
        """
        Send a request again without its tools, after the model rejected them with reasoning_effort 'none', or altogether.

        Such a model can't use function tools on v1/chat/completions at any reasoning effort. It is
        added to :data:`TOOLS_UNSUPPORTED_MODELS`, so that later requests leave out their tools
        before they are sent, and a smarter message names the tools that were left out. The request
        is sent at the LLMClient's own reasoning effort, if it sets one.

        :param completions_kwargs: The rejected request. Its tools are removed from it.
        :param offered_tools: The request's tools.
        :returns: The LLM's response.
        :rtype: ChatCompletion
        :raises openai.BadRequestError: When the provider rejects the request without tools too.
        """
        base_logger.warning(
            "model %s can't use function tools in /v1/chat/completions. Sending the request without its tools.",
            self.model,
        )
        model = str(self.model)
        TOOLS_REQUIRE_NO_REASONING_MODELS.discard(model)
        TOOLS_REJECT_REASONING_EFFORT_MODELS.discard(model)
        TOOLS_UNSUPPORTED_MODELS.add(model)
        completions_kwargs.pop(_InternalKeys.REASONING_EFFORT_KEY, None)
        reasoning_effort = getattr(self, "reasoning_effort", None)
        if reasoning_effort:
            completions_kwargs[_InternalKeys.REASONING_EFFORT_KEY] = reasoning_effort
        apply_model_quirks(completions_kwargs, model)
        self.append_message_tools_unsupported(offered_tools)
        return self.create_completion(completions_kwargs)
