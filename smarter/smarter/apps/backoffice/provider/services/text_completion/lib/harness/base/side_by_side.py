"""
Pair a sample of the LLM's answers with a variant's answer, for a side-by-side A/B test.

:mod:`smarter.apps.backoffice.prompt.experiments` describes the experiment. Once the control, the LLMClient as it is, has written
its final answer, with whatever tools it called, the harness may ask one of the experiment's variants to answer the same
thread. The variant reads the control's tool calls and their results, and is offered no tools of its own, so that the
two answers differ only by the variant's settings. Its answer is screened by the LLMClient's output Guardrails, and
charged as the control's is.

The thread keeps the control's answer, and the prompt's response carries the two answers as a pair
(:class:`~smarter.apps.backoffice.prompt.models.ContentChoice`), which the chat shows in place of the control's. If anything about
the variant's answer goes wrong, the response is the control's answer alone.
"""

from typing import Optional, cast

from openai.types.chat import ChatCompletion, ChatCompletionMessageParam

from smarter.apps.backoffice.prompt.content_choices import public_option
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceOption,
    PromptChatApiExperimentVariant,
)
from smarter.apps.backoffice.prompt.experiments import (
    SIDE_BY_SIDE_QUESTION,
    SessionSettings,
    is_sampled,
    pair_options,
    picked_answers,
    settings_of,
    side_by_side_experiment,
    side_by_side_variant,
)
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.apps.backoffice.prompt.receivers import prompt_id
from smarter.apps.backoffice.prompt.signals import side_by_side_offered
from smarter.apps.backoffice.prompt.tasks.queue import queue_save_content_choice
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    message_id_of,
    role_of,
    with_content,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
    SAMLLMClientSpecConfigExperiment,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import system_message
from smarter.lib.typing import SmarterDictType, required

from .api import (
    provider_api_for,
)
from .completions import (
    CompletionsMixin,
)
from .interview import (
    InterviewsMixin,
)
from .request_response import (
    RequestResponseMixin,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


class SideBySideMixin(InterviewsMixin):
    """
    Pair a sample of the LLM's answers with a variant's, for the LLMClient's side-by-side A/B test.

    See the module's docstring.
    """

    side_by_side: Optional[PromptChatApiExperimentVariant] = None
    """The variant that wrote the second answer of the pair that the response shows, if it shows one."""

    def with_picked_answers(self, thread: list[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
        """
        Return a session's thread with the variants' answers that the person picked from side-by-side pairs.

        :param thread: The session's stored thread, which has the control's answers.
        :returns: The thread, with each answer that the person preferred to the control's in its place.
        """
        if self.prompt is None or not thread:
            return thread
        answers = picked_answers(self.prompt)
        if not answers:
            return thread
        result = []
        for message in thread:
            answer = answers.get(message_id_of(message))
            if answer is not None:
                message = with_content(message, answer)
            result.append(message)
        return result

    def control_answer(self) -> Optional[ChatCompletion]:
        """
        Return the control's final answer, if the prompt ended with one that a variant may be paired with.

        :returns: The answer, or None for a prompt that paused for a tool call's confirmation or a question, or whose
            answer an output Guardrail blocked, or that has no answer of the LLM's.
        """
        if self.confirmation is not None or self.content_choice is not None:
            return None
        response = self.second_response if self.iteration >= 2 else self.first_response
        if response is None or not response.choices:
            return None
        choice = response.choices[0]
        if choice.finish_reason == "content_filter":
            return None
        if choice.message.tool_calls or not choice.message.content:
            return None
        return response

    def offer_side_by_side(self) -> None:
        """
        Pair the control's final answer with a variant's, if the LLMClient's side-by-side A/B test samples it.

        This runs once the control's answer is in the thread. A request to the variant's provider that fails is logged,
        and the response is the control's answer alone.
        """
        if self.prompt is None:
            return
        experiment = side_by_side_experiment(self.prompt.llmclient)
        if experiment is None:
            return
        # a quiz or a survey asks its own questions, and its answers are Smarter's, not the LLM's.
        if self.interview_of_prompt() is not None:
            return
        control = self.control_answer()
        if control is None or not is_sampled(experiment):
            return
        variant = side_by_side_variant(experiment)
        settings = settings_of(self.prompt.llmclient, variant)
        try:
            variant_response = self.variant_completion(settings)
        except SmarterValueError as e:
            logger.warning(
                "prompt %s: variant %s of experiment %s didn't answer: %s",
                prompt_id(self.prompt),
                variant.variant,
                experiment.name,
                e,
            )
            return
        variant_response = self.handle_output_guardrails(variant_response)
        variant_choice = variant_response.choices[0] if variant_response.choices else None
        if variant_choice is None or variant_choice.finish_reason == "content_filter":
            return
        variant_answer = variant_choice.message.content or ""
        if not variant_answer:
            return
        self.side_by_side = PromptChatApiExperimentVariant(
            experiment=experiment.name,
            variant=variant.variant,
            model=variant_response.model,
            temperature=settings.temperature,
        )
        control_content = control.choices[0].message.content or ""
        self.save_side_by_side(experiment, variant.variant, control_content, variant_answer)
        side_by_side_offered.send(
            sender=self.offer_side_by_side,
            prompt=self.prompt,
            experiment=experiment.name,
            variant=variant.variant,
            model=variant_response.model,
        )

    def variant_messages(self, settings: SessionSettings) -> list[ChatCompletionMessageParam]:
        """
        Return the thread that the variant answers: the control's, without its final answer, with the variant's system.

        prompt.

        :param settings: The variant's settings.
        :returns: The messages.
        """
        # the harness that this mixin is part of builds its requests' messages with RequestResponseMixin, which comes
        # later in its method resolution order: see SmarterHarness. cast() says so to the type checker.
        harness = cast(RequestResponseMixin, self)
        messages = list(harness.openai_messages)
        if messages and messages[-1].get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
            messages.pop()
        first_role = messages[0].get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) if messages else None
        if settings.system_role and first_role == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
            messages[0] = system_message(settings.system_role)
        return messages

    def variant_provider(self, settings: SessionSettings) -> Optional[Provider]:
        """
        Return the Provider that answers for a variant, when it isn't the control's.

        :param settings: The variant's settings.
        :returns: The Provider, or None when the variant uses the control's.
        :raises SmarterValueError: If the LLMClient's owner may not use the variant's Provider.
        """
        if not settings.provider or settings.provider == self.provider_name:
            return None
        # imported here: the module that looks up a Provider by its name imports the harness.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.provider.services.text_completion.providers import (
            smarter_compatible_client,
        )

        # the LLMClient's owner, whose Providers the control may use too.
        prompt = required(self.prompt, "prompt")
        user_profile = required(prompt.user_profile, "user_profile")
        provider = smarter_compatible_client.get_client_orm_by_provider_name_and_user(
            settings.provider, user_profile.user
        )
        return provider

    def variant_completion(self, settings: SessionSettings) -> ChatCompletion:
        """
        Ask a variant to answer the control's thread, offering it no tools, and charge its answer.

        The request goes through the variant's Provider's own api, and the harness's model settings are the control's
        again afterwards.

        :param settings: The variant's settings.
        :returns: The variant's answer.
        :raises SmarterValueError: If the variant's Provider can't be used, or rejects or fails the request.
        """
        provider = self.variant_provider(settings)
        provider_model: Optional[Provider] = self.provider
        provider_api = self.provider_api
        model = settings.model or self.default_model
        if provider is not None:
            provider_api = provider_api_for(provider)
            provider_model = provider
            model = settings.model or provider.default_model
        temperature = self.temperature
        if settings.temperature is not None:
            temperature = settings.temperature
        completions_kwargs: SmarterDictType = {
            _InternalKeys.MODEL_KEY: model,
            _InternalKeys.MESSAGES_KEY: self.variant_messages(settings),
            _InternalKeys.TEMPERATURE_KEY: temperature,
            _InternalKeys.MAX_COMPLETION_TOKENS_KEY: settings.max_tokens or self.max_completion_tokens,
        }
        if self.reasoning_effort:
            completions_kwargs[_InternalKeys.REASONING_EFFORT_KEY] = self.reasoning_effort
        # the harness that this mixin is part of sends requests with CompletionsMixin, which comes later in its method
        # resolution order: see SmarterHarness. cast() says so to the type checker.
        harness = cast(CompletionsMixin, self)
        control_model = self.model
        self.model = model
        try:
            response = harness.create_completion(completions_kwargs, provider_api=provider_api)
        except Exception as e:  # pylint: disable=broad-exception-caught
            # the provider's api describes its own errors; anything else is raised as it is.
            rejection = provider_api.rejection_of(e)
            if rejection is None:
                raise
            raise SmarterValueError(f"the provider answered {rejection.status_code}") from e
        finally:
            self.model = control_model
        self.charge_variant(response, required(provider_model, "provider"))
        return response

    def charge_variant(self, response: ChatCompletion, provider: Provider) -> None:
        """
        Charge a variant's answer to its Provider and the LLMClient, as the control's answers are charged.

        The harness's token counts are the control's again afterwards.

        :param response: The variant's answer.
        :param provider: The Provider that wrote it.
        """
        if response.usage is None:
            return
        prompt = required(self.prompt, "prompt")
        control_tokens = (self.prompt_tokens, self.completion_tokens, self.total_tokens)
        self.prompt_tokens = response.usage.prompt_tokens
        self.completion_tokens = response.usage.completion_tokens
        self.total_tokens = response.usage.total_tokens
        try:
            locators = [provider.record_locator, prompt.llmclient.record_locator]
            self._create_charge_by_type(locators, ChargeTypes.PROMPT_COMPLETION.value)
        finally:
            self.prompt_tokens, self.completion_tokens, self.total_tokens = control_tokens

    def control_message_id(self) -> str:
        """
        Return the id of the control's final answer, the thread's last message of the LLM's.

        :returns: The id.
        """
        for message in reversed(self.messages or []):
            if role_of(message) == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
                return message_id_of(message)
        return ""

    def save_side_by_side(
        self, experiment: SAMLLMClientSpecConfigExperiment, variant: str, control_answer: str, variant_answer: str
    ) -> None:
        """
        Save the pair of answers, which waits for the person's pick, and put it in the prompt's response.

        :param experiment: The side-by-side experiment.
        :param variant: The name of the variant that wrote the second answer.
        :param control_answer: The control's answer, which the thread has.
        :param variant_answer: The variant's answer.
        """
        message_id = self.control_message_id()
        options = pair_options(control_answer, variant, variant_answer)
        row = ContentChoice(
            prompt=required(self.prompt, "prompt"),
            message_id=message_id,
            kind=ContentChoice.Kinds.PAIR,
            question=SIDE_BY_SIDE_QUESTION,
            options=options,
            # one answer, both, or neither.
            min_picks=0,
            max_picks=2,
            experiment=experiment.name,
        )
        queue_save_content_choice(row)
        public_options = []
        for option in options:
            public_options.append(PromptChatApiContentChoiceOption.model_validate(public_option(option)))
        self.content_choice = PromptChatApiContentChoice(
            smarter_message_id=message_id,
            kind="pair",
            question=SIDE_BY_SIDE_QUESTION,
            options=public_options,
            min_picks=row.min_picks,
            max_picks=row.max_picks,
            allow_no_opinion=row.offers_no_opinion,
            side_by_side=True,
        )
        logger.info(
            "prompt %s: experiment %s paired the answer with variant %s's, as the question of message %s",
            prompt_id(self.prompt),
            experiment.name,
            variant,
            message_id,
        )


__all__ = ["SideBySideMixin"]
