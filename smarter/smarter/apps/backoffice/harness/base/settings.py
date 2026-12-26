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
    """Reads the provider's url, API key, models, and default model, system role, temperature and maximum tokens."""

    @property
    def base_url(self) -> Optional[str]:
        """
        Get the base URL of the LLM provider.

        This property
        returns the internal _base_url attribute.

        :returns: The base URL of the LLM provider.
        :rtype: Optional[str]
        """
        return self._base_url

    @property
    def url(self) -> Optional[str]:
        """
        Get the full URL for prompt completions.

        This property
        constructs the URL by appending the prompt completions
        endpoint to the base URL.

        :examples:

            If the base URL is "https://api.some-llm-company.com", the full URL will be
            "https://api.some-llm-company.com/v1/prompt/completions".

        :returns: The full URL for prompt completions.
        :rtype: Optional[str]
        """
        return self._base_url + "prompt/completions" if self._base_url else None

    @property
    def api_key(self) -> Optional[str]:
        """
        Get the API key of the LLM provider.

        This property
        returns the unmasked internal _api_key attribute.

        :returns: The unmasked API key of the LLM provider.
        :rtype: Optional[str]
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
        Get the default model of the LLM provider.

        This property
        returns the internal _default_model attribute.

        :returns: The default model of the LLM provider.
        :rtype: Optional[str]
        """
        if self._default_model:
            return self._default_model
        if self.provider:
            return self.provider.default_model
        return None

    @property
    def default_system_role(self) -> Optional[str]:
        """
        Get the default system role of the LLM provider.

        This property
        returns the internal _default_system_role attribute.

        :returns: The default system role of the LLM provider.
        :rtype: Optional[str]
        """
        return self._default_system_role

    @property
    def default_temperature(self) -> Optional[float]:
        """
        Get the default temperature of the LLM provider.

        This property
        returns the internal _default_temperature attribute.

        :returns: The default temperature of the LLM provider.
        :rtype: Optional[float]
        """
        return self._default_temperature

    @property
    def default_max_tokens(self) -> Optional[int]:
        """
        Get the default max completion tokens of the LLM provider.

        This property
        returns the internal _default_max_completion_tokens attribute.

        :returns: The default max completion tokens of the LLM provider.
        :rtype: Optional[int]
        """
        return self._default_max_completion_tokens

    @property
    def valid_chat_completion_models(self) -> Optional[list[str]]:
        """
        Get the list of valid prompt completion models for the LLM provider.

        This property
        returns the internal _valid_chat_completion_models attribute.

        A valid prompt completion model is one that is supported by the LLM provider's
        API for prompt completions.

        :returns: The list of valid prompt completion models.
        :rtype: Optional[list[str]]
        """
        return self._valid_chat_completion_models


__all__ = ["ProviderSettings"]
