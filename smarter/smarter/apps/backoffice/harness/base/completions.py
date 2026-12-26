"""
Send each request of a prompt to the Provider, and learn from the model's rejections what it accepts.

Models differ in which parameters they accept, and the differences change faster than anyone can list them: a
reasoning model rejects a temperature, one model accepts only some reasoning efforts, another rejects function tools
unless its reasoning effort is ``none``, and the search models reject tools altogether. A request that one model
accepts can fail on another with a 400.

So :class:`CompletionsMixin` sends every request through two layers:

1. **What is known.** Before a request is sent,
   :func:`~smarter.lib.openai.model_quirks.apply_model_quirks` changes it to what the model is known to accept, from
   the sets that :mod:`smarter.lib.openai.model_quirks` keeps for each process.
2. **What a rejection teaches.** When the model rejects the request anyway, the Provider's api describes the rejection
   (a :class:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderRejection`: its status, and
   the parameter, reasoning effort or tools that it rejected). :meth:`CompletionsMixin.learn_from_rejection` adds the
   model to the right set, changes the request, and sends it again, at most :data:`~.const.MAX_REQUEST_ATTEMPTS` times.
   A request with tools that is rejected for its tools is sent again with reasoning effort ``none``, then without the
   tools, so that the LLM still answers (:meth:`CompletionsMixin.create_first_completion`). A request that is longer
   than the model's context window is sent again with the conversation compacted
   (:mod:`~smarter.apps.backoffice.harness.base.compaction`).

Every request goes through the prompt's Provider's api, :attr:`~.settings.ProviderSettings.provider_api`, or a
side-by-side variant's (ADR-045), so these rules are the same for every provider.
"""

from http import HTTPStatus
from typing import Optional

from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.harness.signals import (
    RETRY_DEFAULT_TEMPERATURE,
    RETRY_NO_REASONING,
    RETRY_SUPPORTED_EFFORT,
    RETRY_WITHOUT_QUESTIONS,
    RETRY_WITHOUT_TOOLS,
    llm_request_retried,
)
from smarter.apps.backoffice.prompt.content_choices import CONTENT_CHOICE_FUNCTIONS
from smarter.apps.backoffice.provider.services.text_completion.apis.base import (
    ProviderApi,
    ProviderRejection,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.lib import logging
from smarter.lib.openai.model_quirks import (
    DEFAULT_TEMPERATURE_ONLY_MODELS,
    REASONING_EFFORT_NONE,
    SUPPORTED_REASONING_EFFORTS,
    TOOLS_REJECT_REASONING_EFFORT_MODELS,
    TOOLS_REQUIRE_NO_REASONING_MODELS,
    TOOLS_UNSUPPORTED_MODELS,
    apply_model_quirks,
)
from smarter.lib.typing import SmarterDictType

from .attachments import AttachmentsMixin
from .const import (
    MAX_REQUEST_ATTEMPTS,
    should_log,
)
from .model_warnings import (
    ModelWarningsMixin,
)

REJECTIONS_OF_TOOLS = (HTTPStatus.BAD_REQUEST.value, HTTPStatus.NOT_FOUND.value)
"""The statuses with which a provider rejects a request's tools: 400, or 404 from the search models."""

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class CompletionsMixin(ModelWarningsMixin, AttachmentsMixin):
    """
    Send each request of a prompt to v1/chat/completions, changed to what its model accepts.

    The rules that are known before a request is sent are applied by
    :func:`~smarter.lib.openai.model_quirks.apply_model_quirks`. What a model's rejection teaches is
    remembered, and the request is sent again. See :meth:`create_completion` and
    :meth:`create_first_completion`.
    """

    def create_completion(
        self,
        completions_kwargs: SmarterDictType,
        none_is_for_tools: bool = False,
        provider_api: Optional[ProviderApi] = None,
    ) -> ChatCompletion:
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
        - a request of the prompt's own that is longer than the model's context window is sent again with the
          conversation compacted: see :meth:`recover_from_context_overflow`.
        - a request whose images the model can't read is sent again without them: see
          :meth:`~.attachments.AttachmentsMixin.retry_without_images`.

        When the request is accepted, the smarter messages of sandbox mode warn about the
        LLMClient's settings that it left out. See :meth:`warn_about_llmclient_settings`.

        :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
            It is changed in place to what was sent.
        :param none_is_for_tools: Whether the request's reasoning_effort 'none' is there so that the
            model accepts its tools, as :meth:`retry_with_no_reasoning` sets it. If the model rejects
            it, the request is not sent again: the model can't use tools, and the caller sends it
            without them.
        :param provider_api: The api that sends the request, e.g. a side-by-side variant's Provider's. None for the
            prompt's own Provider's, :attr:`provider_api`.
        :returns: The LLM's response.
        :rtype: ChatCompletion
        :raises Exception: The provider's error, when it rejects the request for another reason,
            e.g. its tools, which :meth:`create_first_completion` handles.
        """
        requested_temperature = completions_kwargs.get(_InternalKeys.TEMPERATURE_KEY)
        own_provider = provider_api is None
        if provider_api is None:
            provider_api = self.provider_api
        attempts = 0
        while True:
            attempts += 1
            apply_model_quirks(completions_kwargs, self.model)
            try:
                response = provider_api.complete(self.with_attached_images(completions_kwargs))
            except Exception as e:  # pylint: disable=broad-exception-caught
                # the provider's api describes its own errors; anything else is raised as it is.
                rejection = provider_api.rejection_of(e)
                if rejection is None or attempts >= MAX_REQUEST_ATTEMPTS:
                    raise
                changed = self.change_rejected_request(
                    rejection, completions_kwargs, requested_temperature, none_is_for_tools, own_provider
                )
                if not changed:
                    raise
                continue
            if own_provider:
                self.measure_request(completions_kwargs, response)
            self.warn_about_llmclient_settings(completions_kwargs)
            return response

    def change_rejected_request(
        self,
        rejection: ProviderRejection,
        completions_kwargs: SmarterDictType,
        requested_temperature: Optional[float],
        none_is_for_tools: bool,
        own_provider: bool,
    ) -> bool:
        """
        Change a rejected request to what its rejection says the model accepts, to send it again.

        A request that is longer than the model's context window is compacted, if it is the prompt's own
        (:meth:`recover_from_context_overflow`). Any other 400 teaches what the model accepts
        (:meth:`learn_from_rejection`).

        :param rejection: The provider's rejection.
        :param completions_kwargs: The rejected request, changed in place.
        :param requested_temperature: The request's temperature before any was left out.
        :param none_is_for_tools: Whether the request's reasoning_effort 'none' is there for its tools.
        :param own_provider: Whether the request went to the prompt's own Provider, not a side-by-side variant's.
        :returns: Whether the request may be sent again.
        """
        if rejection.exceeds_context_window:
            if not own_provider:
                return False
            recovered = self.recover_from_context_overflow(rejection, completions_kwargs)
            return recovered
        if self.retry_without_images(rejection, completions_kwargs):
            return True
        if not rejection.is_bad_request:
            return False
        learned = self.learn_from_rejection(rejection, completions_kwargs, requested_temperature, none_is_for_tools)
        return learned

    def recover_from_context_overflow(self, rejection: ProviderRejection, completions_kwargs: SmarterDictType) -> bool:
        """
        Compact the conversation after the model rejected a request as too long, and put it in the request.

        :class:`~.compaction.mixin.CompactionMixin` does it.

        :param rejection: The provider's rejection.
        :param completions_kwargs: The rejected request.
        :returns: False: nothing is compacted here, and the rejection is raised.
        """
        return False

    def measure_request(self, completions_kwargs: SmarterDictType, response: ChatCompletion) -> None:
        """
        Remember the size of a request that the prompt's Provider answered.

        :class:`~.compaction.mixin.CompactionMixin` does it, so that the answer's message keeps it.

        :param completions_kwargs: The request.
        :param response: The provider's answer.
        """

    def learn_from_rejection(
        self,
        rejection: ProviderRejection,
        completions_kwargs: SmarterDictType,
        requested_temperature: Optional[float],
        none_is_for_tools: bool = False,
    ) -> bool:
        """
        Remember what a rejected request teaches about its model, and change the request to be sent again.

        :param rejection: The provider's rejection, as its api describes it.
        :param completions_kwargs: The rejected request, changed in place.
        :param requested_temperature: The request's temperature before any was left out.
        :param none_is_for_tools: Whether the request's reasoning_effort 'none' is there for its tools.
        :returns: Whether the request may be sent again. False when the rejection is about something
            else, or about the tools, which :meth:`create_first_completion` handles.
        :rtype: bool
        """
        model = str(self.model)
        parameter = rejection.parameter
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
            self.send_request_retried(_InternalKeys.TEMPERATURE_KEY, RETRY_DEFAULT_TEMPERATURE)
            return True

        if parameter != _InternalKeys.REASONING_EFFORT_KEY:
            return False
        reasoning_effort = completions_kwargs.get(_InternalKeys.REASONING_EFFORT_KEY)
        if reasoning_effort is None:
            return False
        supported = rejection.supported_reasoning_efforts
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
        self.send_request_retried(_InternalKeys.REASONING_EFFORT_KEY, RETRY_SUPPORTED_EFFORT)
        return True

    def send_request_retried(self, parameter: str, retry: str) -> None:
        """
        Say that the model rejected a request, which is sent again, changed.

        See :data:`~smarter.apps.backoffice.harness.signals.llm_request_retried`.

        :param parameter: What the model rejected, e.g. ``temperature``.
        :param retry: How the request is sent again, e.g.
            :data:`~smarter.apps.backoffice.harness.signals.RETRY_DEFAULT_TEMPERATURE`.
        """
        llm_request_retried.send(
            sender=self.send_request_retried,
            provider_name=self.provider_name,
            model=str(self.model),
            parameter=parameter,
            retry=retry,
        )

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
        :raises Exception: The provider's error, when it rejects the request for another reason.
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
        except Exception as e:  # pylint: disable=broad-exception-caught
            # the provider's api describes its own errors; anything else is raised as it is.
            rejection = self.provider_api.rejection_of(e)
            if rejection is None or rejection.status_code not in REJECTIONS_OF_TOOLS:
                raise
            if rejection.exceeds_context_window:
                # a request that is too long fails without its tools too.
                raise
            if not sends_tools:
                raise
            response = self.retry_after_rejection_of_tools(rejection, completions_kwargs, offered_tools)
            if response is None:
                raise
            return response

    def retry_after_rejection_of_tools(
        self,
        rejection: ProviderRejection,
        completions_kwargs: SmarterDictType,
        offered_tools: list[SmarterDictType],
    ) -> Optional[ChatCompletion]:
        """
        Send a request with tools again, changed to what its rejection says, as :meth:`create_first_completion`.

        explains.

        :param rejection: The provider's rejection of the request, a 400 or a 404.
        :param completions_kwargs: The rejected request.
        :param offered_tools: The request's tools.
        :returns: The LLM's response, or None when the rejection says nothing that a retry could fix.
        :raises Exception: The provider's error, when it rejects the retry.
        """
        parameter = rejection.parameter
        if parameter == _InternalKeys.TOOLS_KEY:
            return self.retry_without_tools(completions_kwargs, offered_tools)
        if parameter != _InternalKeys.REASONING_EFFORT_KEY:
            if self.offers_questions_alone(offered_tools):
                return self.retry_without_questions(completions_kwargs)
            return None
        reasoning_effort = completions_kwargs.get(_InternalKeys.REASONING_EFFORT_KEY)
        if reasoning_effort == REASONING_EFFORT_NONE:
            return self.retry_without_tools(completions_kwargs, offered_tools)
        if not rejection.rejects_tools_at_reasoning_effort:
            return None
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
        :raises Exception: The provider's error, when it rejects the request for another reason.
        """
        completions_kwargs.pop(_InternalKeys.TOOLS_KEY, None)
        completions_kwargs.pop(_InternalKeys.TOOL_CHOICE, None)
        self.send_request_retried(_InternalKeys.TOOLS_KEY, RETRY_WITHOUT_QUESTIONS)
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
        Send a request with tools again, with reasoning_effort 'none', after the model rejected its tools at another.

        effort.

        When the retry succeeds, the model is added to :data:`TOOLS_REQUIRE_NO_REASONING_MODELS`
        if it rejected its tools at its default effort, or to
        :data:`TOOLS_REJECT_REASONING_EFFORT_MODELS` if at the LLMClient's. When the model doesn't
        support 'none', the request is sent without its tools, by :meth:`retry_without_tools`.

        :param completions_kwargs: The rejected request. reasoning_effort is set in it.
        :param offered_tools: The request's tools.
        :param rejected_effort: The reasoning_effort that the model rejected tools at, or None for its default.
        :returns: The LLM's response.
        :rtype: ChatCompletion
        :raises Exception: The provider's error, when it rejects the retry for another reason.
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
        self.send_request_retried(_InternalKeys.TOOLS_KEY, RETRY_NO_REASONING)
        try:
            response = self.create_completion(completions_kwargs, none_is_for_tools=True)
        except Exception as e:  # pylint: disable=broad-exception-caught
            rejection = self.provider_api.rejection_of(e)
            if rejection is None or not rejection.is_bad_request:
                raise
            if rejection.parameter != _InternalKeys.REASONING_EFFORT_KEY:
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
        Send a request again without its tools, after the model rejected them with reasoning_effort 'none', or.

        altogether.

        Such a model can't use function tools on v1/chat/completions at any reasoning effort. It is
        added to :data:`TOOLS_UNSUPPORTED_MODELS`, so that later requests leave out their tools
        before they are sent, and a smarter message names the tools that were left out. The request
        is sent at the LLMClient's own reasoning effort, if it sets one.

        :param completions_kwargs: The rejected request. Its tools are removed from it.
        :param offered_tools: The request's tools.
        :returns: The LLM's response.
        :rtype: ChatCompletion
        :raises Exception: The provider's error, when it rejects the request without tools too.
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
        self.send_request_retried(_InternalKeys.TOOLS_KEY, RETRY_WITHOUT_TOOLS)
        return self.create_completion(completions_kwargs)
