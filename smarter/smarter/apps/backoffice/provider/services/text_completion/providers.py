"""
Smarter.apps.provider.services.text_completion.providers
==================================================================

Service-level entry point for text completions supporting multiple LLM provider companies.
This module provides a unified interface for accessing and managing prompt completion providers,
enabling seamless integration with a variety of large language model (LLM) backends.

**Protocol:**

The Smarter prompt protocol (SmarterChatHarnessProtocol), which returns a
SmarterChatCompletionResponseType. It runs an LLMClient's prompts, with Smarter's
plugins and tools. A request that should reach a provider unchanged goes through
a Proxy instead (:mod:`smarter.apps.backoffice.proxy`).

**Key Features:**

- Centralized access to all configured prompt providers and their handlers.
- Provides default provider selection and handler resolution.
- Abstracts provider-specific complexities, including authentication and model selection.
- Caches provider ORM retrieval, to reduce redundant database queries.
- Logging is switched by the ``PROMPT_LOGGING`` waffle switch.

**Singletons:**

.. py:data:: smarter_compatible_client
   :type: OpenAICompatibleClientFactory

   Singleton instance of :class:`OpenAICompatibleClientFactory`.
   This is the main entry point for consumers needing Smarter-native prompt completion handling.
"""

from typing import List, Optional, Union

from cache_results import cache_results
from django.core.handlers.asgi import ASGIRequest
from django.http import HttpRequest
from pydantic import SecretStr
from rest_framework.request import Request

from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.models import Provider, get_providers
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness import (
    OpenAICompatibleHarness,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.exceptions import SmarterValueError
from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .lib.protocols import (
    SmarterChatCompletionResponseType,
    SmarterChatHarnessProtocol,
)

ProviderRequestType = Union[ASGIRequest, Request, HttpRequest]


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class OpenAICompatibleClientFactory(SmarterHelperMixin):
    """
    Service-level factory for OpenAI-compatible prompt completion clients.

    This class provides a unified interface for the Smarter prompt protocol's handlers,
    across multiple LLM provider backends, abstracting provider-specific complexities such as
    authentication, model selection, and handler resolution.
    """

    @property
    def default_handler_name(self) -> str:
        """
        Returns the name of the platform-wide default provider.

        Read from the cached list of active providers, so that a change of default provider
        applies within seconds, without a restart. If no default provider is found, it raises
        a SmarterValueError.

        :return: The name of the default provider.
        :rtype: str
        :raises SmarterValueError: If no default provider is found.
        """

        provider = next((provider for provider in get_providers() if provider.is_default), None)
        if not provider:
            raise SmarterValueError("Default provider not found")
        return provider.name

    def get_client_orm_by_provider_name_and_user(self, provider_name: str, user: User) -> Provider:
        """
        Retrieves the Provider ORM instance for the given provider name and user.

        :param provider_name: The name of the provider to retrieve.
        :param user: The user for whom to retrieve the provider.
        :return: The Provider ORM instance.
        :rtype: Provider
        :raises SmarterValueError: If the provider is not found for the user.
        """

        @cache_results()
        def get_cached_provider_orm_by_name_and_username(provider_name: str, username: str) -> Provider:

            try:
                provider_orm = (
                    Provider.objects.filter(name=provider_name, is_active=True)
                    .with_read_permission_for(user)  # type: ignore
                    .only("name", "base_url", "api_key")
                    .first()
                )  # type: ignore
                if not provider_orm:
                    raise Provider.DoesNotExist
            except Provider.DoesNotExist as e:
                raise SmarterValueError(f"Provider {provider_name} not found for user {user}.") from e
            except Provider.MultipleObjectsReturned as e:
                provider_orm = Provider.objects.filter(is_default=True, is_active=True).first()  # type: ignore
                if not provider_orm:
                    raise SmarterValueError(f"Provider {provider_name} not found for user {user}.") from e
                logger.warning(
                    f"Multiple default providers found for user {username}. Choosing the first one: {provider_orm}."
                )

            logger.debug(
                "fetched and cached provider ORM for provider_name: %s, username: %s: %s",
                provider_name,
                username,
                provider_orm,
            )
            return provider_orm

        return get_cached_provider_orm_by_name_and_username(provider_name, user.username)  # type: ignore

    def get_smarter_harness(
        self, request: Optional[ProviderRequestType], provider_name: Optional[str] = None, **kwargs
    ) -> SmarterChatHarnessProtocol:
        """
        A convenience method to get a handler by provider name.

        The handler doesn't read ``request``, so code without one, e.g. an Orchestrator's run in a Celery task,
        passes None.

        :param request: The incoming HTTP request object.
        :param provider_name: The name of the provider for which to retrieve the handler. If not provided, the default provider will be used.
        :return: A handler function that can be used to process prompt completion requests according to the Smarter prompt protocol.
        :rtype: SmarterChatHarnessProtocol
        """

        def get_handler(
            user_profile: UserProfile,
            prompt: Prompt,
            data: Union[SmarterDictType, list],
            plugins: Optional[List[PluginBase]] = None,
            prompting_user_profile: Optional[UserProfile] = None,
            smarter_api_key: Optional[SmarterAuthToken] = None,
        ) -> SmarterChatCompletionResponseType:
            """
            Expose the handler method of the default provider.

            The provider is the one that the prompt's user may read: ``user_profile.user``, which is
            the LLMClient's owner, not ``request.user``, which is anonymous on a deployed LLMClient's
            own host. Not the Smarter admin either, who may read every account's providers.

            The prompt is charged to the owner, except for a prompt from the web console's
            workbench, which is charged to ``prompting_user_profile``, the person who is prompting.
            The Smarter API key that authenticated the prompt, ``smarter_api_key``, is charged too.
            """
            client_orm = self.get_client_orm_by_provider_name_and_user(
                provider_name=provider_name or self.default_handler_name, user=user_profile.user
            )
            secret_value = client_orm.api_key.get_secret() if client_orm.api_key else None
            api_key = SecretStr(secret_value) if secret_value is not None else None
            smarter_openai_compatible_provider = OpenAICompatibleHarness(
                provider=client_orm,
                provider_name=client_orm.name,
                base_url=client_orm.base_url,
                api_key=api_key,
                default_model=client_orm.default_model,
            )
            handler = smarter_openai_compatible_provider.harness(
                user_profile,
                prompt,
                data,
                plugins=plugins,
                prompting_user_profile=prompting_user_profile,
                smarter_api_key=smarter_api_key,
            )
            return handler

        return get_handler

    @property
    def all(self) -> List[str]:
        """
        Returns a list of all provider names.

        Read from the cached list of active providers.

        :return: A list of all active provider names.
        :rtype: List[str]
        """
        return [provider.name for provider in get_providers()]

    def handler(
        self, request: ProviderRequestType, provider_name: Optional[str] = None, **kwargs
    ) -> SmarterChatHarnessProtocol:
        """
        A convenience method to get a handler by provider name.

        :param request: The incoming HTTP request object.
        :param provider_name: The name of the provider for which to retrieve the handler. If not provided, the default provider will be used.
        :return: A handler function that can be used to process prompt completion requests.
        :rtype: SmarterChatHarnessProtocol
        """
        return self.get_smarter_harness(request=request, provider_name=provider_name, **kwargs)

    def default_handler(self, request: ProviderRequestType, **kwargs) -> SmarterChatHarnessProtocol:
        """
        A convenience method to get the default handler.

        :param request: The incoming HTTP request object.
        :return: A handler function that can be used to process prompt completion requests.
        :rtype: SmarterChatHarnessProtocol
        """
        return self.handler(request=request, provider_name=self.default_handler_name, **kwargs)


smarter_compatible_client = OpenAICompatibleClientFactory()
