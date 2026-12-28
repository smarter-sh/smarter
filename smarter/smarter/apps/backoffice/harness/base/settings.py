"""
The Provider that a prompt is sent to, and the defaults that it gives the prompt.

A prompt runs against a Provider: the LLM vendor's api that answers it, e.g. OpenAI's, Anthropic's or a self-hosted
model's. :class:`ProviderSettings` reads what the harness needs from it:

- where to send requests, and how to authenticate: its base url and its API key, read from its Secret;
- :attr:`ProviderSettings.provider_api`, the
  :class:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderApi` that speaks its api (the
  Provider's ``api`` field: ``openai-chat-completions`` or ``anthropic-messages``), and through which every request is
  sent (ADR-045);
- the defaults that a prompt uses when its LLMClient sets none: model, system role, temperature and maximum tokens,
  and the models that the Provider offers.
"""

from typing import Optional

from smarter.apps.backoffice.provider.services.text_completion.apis.base import (
    OPENAI_CHAT_COMPLETIONS,
    ProviderApi,
    build_provider_api,
)

from .state import (
    ProviderState,
)


class ProviderSettings(ProviderState):
    """
    The settings that the harness reads from its Provider, as read-only properties.

    They are where to send requests (:attr:`base_url`, :attr:`api_key` and :attr:`provider_api`), and the values that a
    prompt uses when its LLMClient sets none, e.g. :attr:`default_model`.
    """

    @property
    def base_url(self) -> Optional[str]:
        """
        Return the root url of the provider's api, e.g. ``https://api.openai.com/v1/``.

        :returns: The url, or None if the harness was created without one.
        """
        return self._base_url

    @property
    def url(self) -> Optional[str]:
        """
        Return the url that the prompt's requests are sent to, which the note about the prompt's settings shows.

        It depends on the api that the Provider speaks, e.g. ``https://api.openai.com/v1/chat/completions``, or
        ``https://api.anthropic.com/v1/messages``.

        :returns: The url, or None if the harness has no base url.
        """
        return self.provider_api.request_url

    @property
    def api_key(self) -> Optional[str]:
        """
        Return the API key of the provider, unmasked.

        Never log it.

        :returns: The key, or None if the Provider's Secret has none.
        """
        return self._api_key

    @property
    def provider_api(self) -> ProviderApi:
        """
        Return the api of the LLM provider, which sends the prompt's requests to it in its own format (ADR-045).

        It is built at each use, from the provider's base url and api key as they are then. Its kind is the one that the
        Provider's ``api`` field names: OpenAI's Chat Completions, for a harness without a Provider.

        :returns: The api.
        """
        api = OPENAI_CHAT_COMPLETIONS
        if self.provider is not None:
            api = self.provider.api
        provider_api = build_provider_api(api, self.base_url, self.api_key)
        return provider_api

    @property
    def default_model(self) -> Optional[str]:
        """
        Return the model of a prompt whose LLMClient sets none.

        :returns: The model that the harness was given, or else its Provider's default.
        """
        if self._default_model:
            return self._default_model
        if self.provider:
            return self.provider.default_model
        return None

    @property
    def default_system_role(self) -> Optional[str]:
        """
        Return the system role of a prompt whose LLMClient sets none.

        :returns: The system role. It is the platform's default unless the harness was given another.
        """
        return self._default_system_role

    @property
    def default_temperature(self) -> Optional[float]:
        """
        Return the temperature of a prompt whose LLMClient sets none.

        :returns: The temperature. It is the platform's default unless the harness was given another.
        """
        return self._default_temperature

    @property
    def default_max_tokens(self) -> Optional[int]:
        """
        Return the most completion tokens of a prompt whose LLMClient sets no limit.

        :returns: The number of tokens. It is the platform's default unless the harness was given another.
        """
        return self._default_max_completion_tokens

    @property
    def valid_chat_completion_models(self) -> Optional[list[str]]:
        """
        Return the models that the default model must be one of.

        :returns: The names of the models, or None to accept any.
        """
        return self._valid_chat_completion_models


__all__ = ["ProviderSettings"]
