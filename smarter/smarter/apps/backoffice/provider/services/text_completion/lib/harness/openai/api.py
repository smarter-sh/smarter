"""
The api of OpenAI's v1/chat/completions, which most LLM providers offer: Smarter's own format, sent as it is.

Smarter's requests and answers are already in this api's format (ADR-045), so :class:`OpenAIChatCompletionsApi`
sends a request as it is, with the ``openai`` package, and describes the package's errors for the harness.
"""

from typing import Optional

import openai
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.provider.egress import configure_openai_module
from smarter.apps.backoffice.provider.services.text_completion.lib.exception_map import (
    provider_error_status_and_message,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api import (
    ProviderApi,
    ProviderRejection,
)
from smarter.lib.openai.model_quirks import (
    rejected_parameter,
    rejects_tools_at_reasoning_effort,
    supported_reasoning_efforts,
)
from smarter.lib.typing import SmarterDictType


class OpenAIChatCompletionsApi(ProviderApi):
    """
    The api of OpenAI's v1/chat/completions, for one Provider.

    :param base_url: The Provider's base url.
    :param api_key: The Provider's api key.
    """

    def complete(self, completions_kwargs: SmarterDictType) -> ChatCompletion:
        """
        Send a request to the Provider's v1/chat/completions, and return its answer.

        The ``openai`` package's module-level client is pointed at the Provider before each request, since one
        prompt may send requests to two Providers, e.g. in a side-by-side test.

        :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
        :returns: The answer.
        :raises openai.OpenAIError: If the Provider rejects or fails the request.
        """
        # a custom Provider's host is called through the tool worker (ADR-038): see smarter.apps.backoffice.provider.egress.
        configure_openai_module(self.base_url, self.api_key)
        response = openai.chat.completions.create(**completions_kwargs)
        return response

    def request_body(self, completions_kwargs: SmarterDictType) -> SmarterDictType:
        """
        Return the JSON body of a request: the keyword arguments of ``openai.chat.completions.create()`` are its body.

        :param completions_kwargs: The request.
        :returns: A copy of the request.
        """
        body = dict(completions_kwargs)
        return body

    def rejection_of(self, error: BaseException) -> Optional[ProviderRejection]:
        """
        Describe an error of the ``openai`` package: the Provider's status and message, and what it rejected.

        :param error: The error.
        :returns: Its description, or None if it isn't the ``openai`` package's.
        """
        if not isinstance(error, openai.OpenAIError):
            return None
        status_code, message = provider_error_status_and_message(error)
        if not isinstance(error, openai.APIStatusError):
            return ProviderRejection(status_code=status_code, message=message)
        rejection = ProviderRejection(
            status_code=status_code,
            message=message,
            parameter=rejected_parameter(error),
            supported_reasoning_efforts=supported_reasoning_efforts(error),
            rejects_tools_at_reasoning_effort=rejects_tools_at_reasoning_effort(error),
        )
        return rejection


__all__ = ["OpenAIChatCompletionsApi"]
