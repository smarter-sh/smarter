"""The settings of a provider: its url, its API key, and the defaults of a prompt."""

from typing import Optional

from smarter.apps.backoffice.provider.services.text_completion.lib.chat_provider_base.state import (
    ProviderState,
)


class ProviderSettings(ProviderState):
    """Reads the provider's url, API key, models, and default model, system role, temperature and maximum tokens."""

    @property
    def base_url(self) -> Optional[str]:
        """
        Get the base URL of the prompt provider_name.

        This property
        returns the internal _base_url attribute.

        :returns: The base URL of the prompt provider_name.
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
        Get the API key of the prompt provider_name.

        This property
        returns the unmasked internal _api_key attribute.

        :returns: The unmasked API key of the prompt provider_name.
        :rtype: Optional[str]
        """
        return self._api_key

    @property
    def default_model(self) -> Optional[str]:
        """
        Get the default model of the prompt provider_name.

        This property
        returns the internal _default_model attribute.

        :returns: The default model of the prompt provider_name.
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
        Get the default system role of the prompt provider_name.

        This property
        returns the internal _default_system_role attribute.

        :returns: The default system role of the prompt provider_name.
        :rtype: Optional[str]
        """
        return self._default_system_role

    @property
    def default_temperature(self) -> Optional[float]:
        """
        Get the default temperature of the prompt provider_name.

        This property
        returns the internal _default_temperature attribute.

        :returns: The default temperature of the prompt provider_name.
        :rtype: Optional[float]
        """
        return self._default_temperature

    @property
    def default_max_tokens(self) -> Optional[int]:
        """
        Get the default max completion tokens of the prompt provider_name.

        This property
        returns the internal _default_max_completion_tokens attribute.

        :returns: The default max completion tokens of the prompt provider_name.
        :rtype: Optional[int]
        """
        return self._default_max_completion_tokens

    @property
    def valid_chat_completion_models(self) -> Optional[list[str]]:
        """
        Get the list of valid prompt completion models for the prompt provider_name.

        This property
        returns the internal _valid_chat_completion_models attribute.

        A valid prompt completion model is one that is supported by the prompt provider_name's
        API for prompt completions.

        :returns: The list of valid prompt completion models.
        :rtype: Optional[list[str]]
        """
        return self._valid_chat_completion_models


__all__ = ["ProviderSettings"]
