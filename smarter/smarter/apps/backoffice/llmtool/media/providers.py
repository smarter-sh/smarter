"""
The Provider that makes an LLMClient's media, and its OpenAI client.

An LLMClient's ``spec.config.media`` names a Provider for each kind of media, or uses the LLMClient's own. Apply checks
it (:meth:`~smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.conversion.LLMClientBrokerConversion.verify_media_model`),
and the tools find it again when the LLM calls one, with the same rules: an active Provider that the LLMClient's owner
may read, which speaks OpenAI's api, whose image, speech and transcription endpoints Smarter calls.
"""

from typing import Optional, Union

import openai
from django.contrib.auth.models import AnonymousUser, User

from smarter.apps.backoffice.provider.models import Provider, ProviderApis
from smarter.common.exceptions import SmarterConfigurationError

MEDIA_TIMEOUT_SECONDS = 120.0
"""How long one media request may take: an image takes up to a minute."""

MEDIA_MAX_RETRIES = 1
"""How many times a failed media request is sent again."""


def media_provider(provider_name: Optional[str], user: Optional[Union[User, AnonymousUser]]) -> Optional[Provider]:
    """
    Return the active Provider of a name that a user may read.

    :param provider_name: The Provider's name.
    :param user: The LLMClient's owner.
    :returns: The Provider, or None if there is none, or the user may not read it.
    """
    if not provider_name or user is None:
        return None
    providers = Provider.objects.filter(is_active=True, name=provider_name)
    readable = providers.with_read_permission_for(user)  # type: ignore[attr-defined]
    provider: Optional[Provider] = readable.first()
    return provider


def speaks_openai(provider: Provider) -> bool:
    """
    Return whether a Provider speaks OpenAI's api, the one whose media endpoints Smarter calls.

    :param provider: The Provider.
    :returns: True for a Provider whose ``api`` is OpenAI's chat completions.
    """
    return provider.api == ProviderApis.OPENAI_CHAT_COMPLETIONS.value


def media_client(provider: Provider) -> openai.OpenAI:
    """
    Return an OpenAI client of a Provider, for its media endpoints.

    :param provider: The Provider, which speaks OpenAI's api.
    :returns: The client, which sends its requests through the egress transport, as a completion's does.
    :raises SmarterConfigurationError: If the Provider doesn't speak OpenAI's api.
    """
    # imported here, because the harness, which offers the media tools, imports this module.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api import (
        provider_api_for,
    )
    from smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.api import (
        OpenAIChatCompletionsApi,
    )

    provider_api = provider_api_for(provider, timeout=MEDIA_TIMEOUT_SECONDS, max_retries=MEDIA_MAX_RETRIES)
    if not isinstance(provider_api, OpenAIChatCompletionsApi):
        raise SmarterConfigurationError(f"Provider {provider.name} doesn't speak OpenAI's api, so it makes no media.")
    client = provider_api.client()
    return client


__all__ = ["MEDIA_MAX_RETRIES", "MEDIA_TIMEOUT_SECONDS", "media_client", "media_provider", "speaks_openai"]
