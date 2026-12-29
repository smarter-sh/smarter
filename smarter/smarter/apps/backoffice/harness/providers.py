"""
How the rest of Smarter obtains a harness: the factory that builds one for a Provider.

Code that runs a prompt, e.g. the chat api's view or an Orchestrator's worker, uses :data:`smarter_compatible_client`,
the one instance of :class:`OpenAICompatibleClientFactory`:

.. code-block:: python

    handler = smarter_compatible_client.get_smarter_harness(request=None, provider_name="openai")
    response = handler(user_profile, prompt, data, plugins=plugins)

The handler (:class:`~smarter.apps.backoffice.harness.protocols.SmarterChatHarnessProtocol`) does the following each
time that it is called:

1. It finds the Provider by its name, among those that the LLMClient's owner may use. Without a name, it uses the
   platform's default Provider.
2. It reads the Provider's API key from its Secret.
3. It creates a :class:`~smarter.apps.backoffice.harness.harness.SmarterHarness` for the Provider, which runs the one
   prompt.

A request that should reach a provider unchanged doesn't use a harness. It goes through a Proxy
(:mod:`smarter.apps.backoffice.proxy`).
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
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.common.exceptions import SmarterValueError
from smarter.common.mixins import SmarterHelperMixin
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.typing import SmarterDictType

from .harness import (
    SmarterHarness,
)
from .protocols import (
    SmarterChatCompletionResponseType,
    SmarterChatHarnessProtocol,
)

ProviderRequestType = Union[ASGIRequest, Request, HttpRequest]
"""The request types that a caller may pass to the factory: Django's, or REST framework's."""


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the ``PROMPT_LOGGING`` waffle switch is on.

    :param level: The level of the log entry, unused.
    :returns: True if the switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class OpenAICompatibleClientFactory(SmarterHelperMixin):
    """
    Builds the handler that runs a prompt with a given Provider.

    The factory holds no state of its own, so the platform shares one instance, :data:`smarter_compatible_client`:

    - :meth:`get_smarter_harness` returns the handler of a Provider. :meth:`handler` and :meth:`default_handler` are
      shorter forms of it.
    - :attr:`all` and :attr:`default_handler_name` list the active Providers and name the default one.
    """

    @property
    def default_handler_name(self) -> str:
        """
        Return the name of the platform's default Provider.

        It is read from the cached list of active Providers, so that a change of the default applies within seconds,
        without a restart.

        :returns: The Provider's name.
        :raises SmarterValueError: If no active Provider is the default.
        """

        provider = next((provider for provider in get_providers() if provider.is_default), None)
        if not provider:
            raise SmarterValueError("Default provider not found")
        return provider.name

    def get_client_orm_by_provider_name_and_user(self, provider_name: str, user: User) -> Provider:
        """
        Return the active Provider of a name that a user may read.

        The result is cached by the names of the Provider and the user.

        :param provider_name: The Provider's name, e.g. ``openai``.
        :param user: The user, whose own Providers and those shared with them are searched.
        :returns: The Provider.
        :raises SmarterValueError: If the user may read no active Provider of that name.
        """

        @cache_results()
        def get_cached_provider_orm_by_name_and_username(provider_name: str, username: str) -> Provider:
            """
            Read the Provider from the database.

            The result is cached.

            :param provider_name: The Provider's name.
            :param username: The user's name, which is part of the cache key. The query itself uses the enclosing
                ``user``.
            :returns: The Provider.
            :raises SmarterValueError: If the user may read no active Provider of that name.
            """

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
                    f"Multiple default providers found for user {mask_email(username)}. Choosing the first one: {provider_orm}."
                )

            logger.debug(
                "fetched and cached provider ORM for provider_name: %s, username: %s: %s",
                provider_name,
                mask_email(username),
                provider_orm,
            )
            return provider_orm

        return get_cached_provider_orm_by_name_and_username(provider_name, user.username)  # type: ignore

    def get_smarter_harness(
        self, request: Optional[ProviderRequestType], provider_name: Optional[str] = None, **kwargs
    ) -> SmarterChatHarnessProtocol:
        """
        Return the handler that runs prompts with a Provider.

        The Provider is looked up when the handler is called, not here.

        :param request: The HTTP request. The handler doesn't read it, so code without one, e.g. an Orchestrator's run
            in a Celery task, passes None.
        :param provider_name: The Provider's name, or None for the platform's default Provider.
        :param kwargs: Unused.
        :returns: The handler.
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
            Run a prompt with the Provider, and return the result.

            The Provider is one that the LLMClient's owner may read, i.e. ``user_profile.user``. It is not that of the
            request's user, who is anonymous on a deployed LLMClient's own host, nor of the Smarter admin, who may read
            every account's Providers.

            The prompt is charged to the owner. The exception is a prompt from the web console's workbench, which is
            charged to the person who is prompting. The Smarter API key that authenticated the prompt is charged too.

            :param user_profile: The profile of the LLMClient's owner.
            :param prompt: The chat session.
            :param data: The request: its messages and settings.
            :param plugins: The LLMClient's plugins.
            :param prompting_user_profile: The profile of the person who is prompting in the workbench, if any.
            :param smarter_api_key: The Smarter API key that authenticated the prompt, if any.
            :returns: The LLM's response.
            :raises SmarterValueError: If the owner may read no active Provider of that name.
            """
            client_orm = self.get_client_orm_by_provider_name_and_user(
                provider_name=provider_name or self.default_handler_name, user=user_profile.user
            )
            secret_value = client_orm.api_key.get_secret() if client_orm.api_key else None
            api_key = SecretStr(secret_value) if secret_value is not None else None
            smarter_openai_compatible_provider = SmarterHarness(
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
        Return the names of the active Providers, from the cached list.

        :returns: The names.
        """
        return [provider.name for provider in get_providers()]

    def handler(
        self, request: ProviderRequestType, provider_name: Optional[str] = None, **kwargs
    ) -> SmarterChatHarnessProtocol:
        """
        Return the handler that runs prompts with a Provider: see :meth:`get_smarter_harness`.

        :param request: The HTTP request, which the handler doesn't read.
        :param provider_name: The Provider's name, or None for the platform's default Provider.
        :param kwargs: Unused.
        :returns: The handler.
        """
        return self.get_smarter_harness(request=request, provider_name=provider_name, **kwargs)

    def default_handler(self, request: ProviderRequestType, **kwargs) -> SmarterChatHarnessProtocol:
        """
        Return the handler that runs prompts with the platform's default Provider.

        :param request: The HTTP request, which the handler doesn't read.
        :param kwargs: Unused.
        :returns: The handler.
        :raises SmarterValueError: If no active Provider is the default.
        """
        return self.handler(request=request, provider_name=self.default_handler_name, **kwargs)


smarter_compatible_client = OpenAICompatibleClientFactory()
"""The factory that all of Smarter shares."""
