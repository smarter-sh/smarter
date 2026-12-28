"""
The cached lookups of Providers and their models by name, which answer a prompt's request for its Provider.

- :func:`get_cached_active_provider_for_user` returns a Provider that a user may read. The others check no permission.
- :func:`get_provider` and :func:`get_providers` return one active Provider, or all of them.
- :func:`get_model_for_provider` and :func:`get_models_for_provider` return the settings of a Provider's models, each a
  :class:`ProviderModelTypedDict`.

It is a separate module because it needs both :class:`Provider` and :class:`ProviderModel`, which imports the first.
"""

from typing import Optional, TypedDict

from cache_results import cache_results

from smarter.apps.backoffice.provider.manifest.enum import ProviderModelEnum
from smarter.apps.core.account.caching import get_cached_user_for_username
from smarter.apps.core.account.models import User
from smarter.common.exceptions import (
    SmarterBusinessRuleViolationError,
    SmarterValueError,
)
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .provider import Provider
from .provider_model import ProviderModel

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)

CACHE_TIMEOUT = int(60 / 2)  # 30 seconds
"""
Seconds that this module's functions, e.g. :func:`get_provider`, cache a Provider or a model: 30.

A prompt reads its Provider on every request, so the lookups are cached. The time is short so that a Provider that is
deactivated stops answering prompts soon after.
"""


class ProviderModelTypedDict(TypedDict):
    """
    The settings of one Provider's model, with its Provider's name, url and API key.

    :func:`get_model_for_provider` returns one, so that a caller can send the model a request without reading either
    row. Its keys are the values of :class:`~smarter.apps.backoffice.provider.manifest.enum.ProviderModelEnum`.
    ``api_key`` is the key itself, not masked, so the dictionary must never be logged.
    """

    api_key: str
    provider_name: str
    provider_id: int
    # None for a provider whose client uses its own default url.
    base_url: Optional[str]
    model: str
    max_completion_tokens: int
    temperature: float
    top_p: float
    supports_streaming: bool
    supports_tools: bool
    supports_text_input: bool
    supports_image_input: bool
    supports_audio_input: bool
    supports_embedding: bool
    supports_fine_tuning: bool
    supports_search: bool
    supports_code_interpreter: bool
    supports_image_generation: bool
    supports_audio_generation: bool
    supports_text_generation: bool
    supports_translation: bool
    supports_summarization: bool


@cache_results(timeout=CACHE_TIMEOUT)
def get_provider(provider_name: str) -> Provider:
    """
    Return the active Provider of this name, whoever owns it.

    It checks no permission: :func:`get_cached_active_provider_for_user` returns only a Provider that a user may read.
    The result is cached for :data:`CACHE_TIMEOUT` seconds.

    :param provider_name: The Provider's name, e.g. ``openai``.
    :returns: The Provider.
    :raises SmarterValueError: If no Provider has this name.
    :raises SmarterBusinessRuleViolationError: If the Provider, or the account that owns it, is not active.
    """

    try:
        provider = Provider.objects.get(name=provider_name)
    except Provider.DoesNotExist as e:
        raise SmarterValueError(f"Provider {provider_name} does not exist.") from e

    if not provider.user_profile.account.is_active:
        raise SmarterBusinessRuleViolationError(
            f"Provider account {provider.user_profile.account.account_number} is not active."
        )

    # the Provider might be inactive for a variety of reasons: suspended, flagged, deprecated, or something else.
    # We don't care why we just want to know if it is active or not.
    if not provider.is_active:
        raise SmarterBusinessRuleViolationError(f"Provider {provider_name} is not active.")

    logger.debug("Fetched and cached provider %s for provider_name: %s", provider, provider_name)
    return provider


@cache_results(timeout=CACHE_TIMEOUT)
def get_cached_active_provider_for_user(provider_name: str, username: str) -> Optional[Provider]:
    """
    Return the active Provider of this name that the user may read, or None.

    Prompts and guardrails look up their Provider on every request, so the result is cached for :data:`CACHE_TIMEOUT`
    seconds.

    .. code-block:: python

        provider = get_cached_active_provider_for_user("openai", request.user.username)

    :param provider_name: The Provider's name.
    :param username: The username of the user who reads the Provider.
    :returns: The Provider, or None if there is no such active Provider that the user may read.
    """
    try:
        user = get_cached_user_for_username(username=username)
    except User.DoesNotExist:
        return None
    provider = Provider.objects.filter(is_active=True, name=provider_name).with_read_permission_for(user).first()  # type: ignore[attr-defined]
    logger.debug(
        "Fetched and cached provider %s for provider_name: %s, username: %s",
        provider,
        provider_name,
        mask_email(username),
    )
    return provider


@cache_results(timeout=CACHE_TIMEOUT)
def get_providers() -> list[Provider]:
    """
    Return every active Provider, whoever owns it, with its owner and account already read.

    It checks no permission. The result is cached for :data:`CACHE_TIMEOUT` seconds.

    :returns: The Providers, or an empty list if none is active.
    """
    try:
        providers = Provider.objects.filter(is_active=True).select_related(
            "user_profile", "user_profile__account", "user_profile__user"
        )
    except Provider.DoesNotExist as e:
        raise SmarterValueError("No active providers found.") from e

    logger.debug("Fetched and cached providers: %s", list(providers))
    return list(providers)


@cache_results(timeout=CACHE_TIMEOUT)
def get_model_for_provider(provider_name: str, model_name: Optional[str] = None) -> ProviderModelTypedDict:
    """
    Return the settings of one of a Provider's active models, with the Provider's url and production API key.

    The result is cached for :data:`CACHE_TIMEOUT` seconds.

    .. code-block:: python

        model = get_model_for_provider("openai", "gpt-5.5")
        model["base_url"]  # https://api.openai.com/v1/
        model["supports_tools"]  # True

    :param provider_name: The Provider's name, e.g. ``openai``.
    :param model_name: The model's name, or None for the Provider's default model.
    :returns: The model's settings. They contain the API key itself, so never log them.
    :raises SmarterValueError: If there is no such Provider or model, or the Provider has no default model.
    :raises SmarterBusinessRuleViolationError: If the Provider, its owner's account, or the model is not active.
    :raises SmarterConfigurationError: If the environment has no production API key for the Provider.
    """
    provider = get_provider(provider_name=provider_name)

    # the Provider might be inactive for a variety of reasons: suspended, flagged, deprecated, or something else.
    # We don't care why we just want to know if it is active or not.
    if not provider.is_active:
        raise SmarterBusinessRuleViolationError(f"Provider {provider_name} is not active.")

    # 3.) get the model for the provider
    if model_name is not None:
        try:
            model = ProviderModel.objects.get(provider=provider, name=model_name)
        except ProviderModel.DoesNotExist as e:
            raise SmarterValueError(f"Model {model_name} for provider {provider_name} does not exist.") from e
    else:
        try:
            model = ProviderModel.objects.get(provider=provider, is_default=True)
        except ProviderModel.DoesNotExist as e:
            raise SmarterValueError(f"No default model found for provider {provider_name}.") from e

    # The model is periodically re-verified and is therefore subject to being inactived if any of
    # it's verification tests fail.
    # Again, we don't care why it is inactive, we just want to know if it is active or not.
    if not model.is_active:
        raise SmarterBusinessRuleViolationError(f"Model {model_name} for provider {provider_name} is not active.")

    logger.debug("Fetched and cached model %s for provider_name: %s, model_name: %s", model, provider_name, model_name)
    return {
        ProviderModelEnum.API_KEY.value: provider.production_api_key(mask=False),
        ProviderModelEnum.PROVIDER_NAME.value: provider.name,
        ProviderModelEnum.PROVIDER_ID.value: provider.id,  # type: ignore[union-attr]
        ProviderModelEnum.BASE_URL.value: provider.base_url,
        ProviderModelEnum.MODEL.value: model.name,
        ProviderModelEnum.MAX_TOKENS.value: model.max_completion_tokens,
        ProviderModelEnum.TEMPERATURE.value: model.temperature,
        ProviderModelEnum.TOP_P.value: model.top_p,
        ProviderModelEnum.SUPPORTS_STREAMING.value: model.supports_streaming,
        ProviderModelEnum.SUPPORTS_TOOLS.value: model.supports_tools,
        ProviderModelEnum.SUPPORTS_TEXT_INPUT.value: model.supports_text_input,
        ProviderModelEnum.SUPPORTS_IMAGE_INPUT.value: model.supports_image_input,
        ProviderModelEnum.SUPPORTS_AUDIO_INPUT.value: model.supports_audio_input,
        ProviderModelEnum.SUPPORTS_EMBEDDING.value: model.supports_embedding,
        ProviderModelEnum.SUPPORTS_FINE_TUNING.value: model.supports_fine_tuning,
        ProviderModelEnum.SUPPORTS_SEARCH.value: model.supports_search,
        ProviderModelEnum.SUPPORTS_CODE_INTERPRETER.value: model.supports_code_interpreter,
        ProviderModelEnum.SUPPORTS_IMAGE_GENERATION.value: model.supports_image_generation,
        ProviderModelEnum.SUPPORTS_AUDIO_GENERATION.value: model.supports_audio_generation,
        ProviderModelEnum.SUPPORTS_TEXT_GENERATION.value: model.supports_text_generation,
        ProviderModelEnum.SUPPORTS_TRANSLATION.value: model.supports_translation,
        ProviderModelEnum.SUPPORTS_SUMMARIZATION.value: model.supports_summarization,
    }


@cache_results(timeout=CACHE_TIMEOUT)
def get_models_for_provider(provider_name: str) -> list[ProviderModelTypedDict]:
    """
    Return the settings of each of a Provider's active models, as :func:`get_model_for_provider` returns one's.

    The result is cached for :data:`CACHE_TIMEOUT` seconds.

    :param provider_name: The Provider's name, e.g. ``openai``.
    :returns: The models' settings, or an empty list if the Provider has no active model.
    :raises SmarterValueError: If no Provider has this name.
    :raises SmarterBusinessRuleViolationError: If the Provider, or the account that owns it, is not active.
    :raises SmarterConfigurationError: If the environment has no production API key for the Provider.
    """
    provider = get_provider(provider_name=provider_name)
    provider_models = ProviderModel.objects.filter(provider=provider, is_active=True)

    logger.debug("Fetched and cached models for provider_name: %s, models: %s", provider_name, list(provider_models))
    return [
        get_model_for_provider(provider_name=provider_name, model_name=provider_model.name)
        for provider_model in provider_models
    ]


__all__ = [
    "CACHE_TIMEOUT",
    "ProviderModelTypedDict",
    "get_cached_active_provider_for_user",
    "get_model_for_provider",
    "get_models_for_provider",
    "get_provider",
    "get_providers",
]
