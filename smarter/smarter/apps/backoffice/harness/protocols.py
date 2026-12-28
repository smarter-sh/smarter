"""
The signature of a prompt's handler: the function that takes a person's message and returns the LLM's answer.

The code that starts a prompt, e.g. the chat api's view, doesn't create a harness itself. It asks
:data:`~smarter.apps.backoffice.harness.providers.smarter_compatible_client` for a handler of the LLMClient's Provider,
and calls it. This module defines what the two sides agree on:

- :class:`SmarterChatHarnessProtocol`: the handler's parameters.
- :data:`SmarterChatCompletionResponseType`: what it returns.

The protocol is a :class:`typing.Protocol`, so any function with the same signature satisfies it, without inheriting
from anything. A type checker verifies the match, and nothing checks it at run time. A test can therefore replace the
handler with a plain function.
"""

from typing import (
    List,
    Optional,
    Protocol,
    Union,
)

from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.lib.django.http.shortcuts import (
    SmarterHttpResponseBadRequest,
    SmarterHttpResponseForbidden,
    SmarterHttpResponseNotFound,
)
from smarter.lib.typing import SmarterDictType

SmarterChatCompletionResponseType = Union[
    SmarterDictType,
    SmarterHttpResponseForbidden,
    SmarterHttpResponseNotFound,
    SmarterHttpResponseBadRequest,
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
]
"""
What a prompt's handler may return: a dictionary, or one of Smarter's HTTP responses.

The harness always returns a dictionary, for a success and for a failure, with the HTTP status in its ``statusCode``.
See :func:`~smarter.apps.backoffice.harness.utils.http_response_factory`. The type also allows an HTTP response, for a
handler that builds one itself.
"""


class SmarterChatHarnessProtocol(Protocol):
    """
    The signature of a prompt's handler, which runs one prompt of a chat session and returns the response.

    :meth:`~smarter.apps.backoffice.harness.providers.OpenAICompatibleClientFactory.get_smarter_harness` returns such a
    function:

    .. code-block:: python

        handler = smarter_compatible_client.get_smarter_harness(request=None, provider_name="openai")
        response = handler(user_profile, prompt, data, plugins=plugins)

    See :meth:`__call__` for the parameters.
    """

    def __call__(
        self,
        user_profile: UserProfile,
        prompt: Prompt,
        data: Union[SmarterDictType, list],
        plugins: Optional[List[PluginBase]] = None,
        prompting_user_profile: Optional[UserProfile] = None,
        smarter_api_key: Optional[SmarterAuthToken] = None,
    ) -> SmarterChatCompletionResponseType:
        """
        Run a prompt, and return its response.

        :param user_profile: The LLMClient owner's profile, whose Provider and Secrets the prompt uses.
        :param prompt: The chat session.
        :param data: The body of the request, which holds the person's message.
        :param plugins: The LLMClient's plugins, from which the harness selects those that suit the message, or None.
        :param prompting_user_profile: The profile of the person who prompts from the web console's workbench, who is
            charged for the prompt. None for any other prompt, which is charged to the LLMClient's owner.
        :param smarter_api_key: The Smarter API key that authenticated the prompt, which is charged too, and whose
            budgets it must respect. None for a prompt that no key authenticated.
        :returns: The response: the LLM's answer, or the error, with its HTTP status.
        """
        ...


__all__ = [
    "SmarterChatHarnessProtocol",
    "SmarterChatCompletionResponseType",
]
