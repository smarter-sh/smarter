"""
The api of OpenAI's v1/chat/completions, which most LLM providers offer and whose format is Smarter's own.

Smarter's requests and answers are already in this api's format (ADR-045), so :class:`OpenAIChatCompletionsApi` sends a
request as it is, with the ``openai`` package, and describes the package's errors for the harness.

The harness sends its requests through the package's module-level client, ``openai.chat.completions.create()``. A caller
that sets a timeout or retries of its own, e.g. a guardrail's LLM judge, gets a client of its own instead,
:meth:`OpenAIChatCompletionsApi.client`, since the module-level client's options are shared by every request of the
process. That client also serves the endpoints that only OpenAI's api has, e.g. a guardrail's embeddings.
"""

from typing import Optional

import openai
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.provider.egress import (
    configure_openai_module,
    provider_http_client,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.exception_map import (
    provider_error_status_and_message,
)
from smarter.lib.openai.model_quirks import (
    rejected_parameter,
    rejects_tools_at_reasoning_effort,
    supported_reasoning_efforts,
)
from smarter.lib.typing import SmarterDictType

from .base import (
    ProviderApi,
    ProviderRejection,
)
from .context_overflow import (
    context_overflow_of,
)


class OpenAIChatCompletionsApi(ProviderApi):
    """
    The api of OpenAI's v1/chat/completions, for one Provider.

    :param base_url: The Provider's base url.
    :param api_key: The Provider's api key.
    :param timeout: How long one request may take, in seconds, or None for the SDK's default.
    :param max_retries: How many times a failed request is sent again, or None for the SDK's default.
    """

    _client: Optional[openai.OpenAI] = None

    def client(self) -> openai.OpenAI:
        """
        Return a client of the Provider's api, with this api's timeout and retries, built on the first call.

        :returns: The client, which sends its requests through the egress transport (ADR-038).
        """
        if self._client is None:
            self._client = openai.OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                http_client=provider_http_client(),
                **self.client_options(),
            )
        return self._client

    @property
    def request_url(self) -> Optional[str]:
        """
        Return the url of the Provider's chat completions, e.g. ``https://api.openai.com/v1/chat/completions``.

        :returns: The url, or None without a base url, when the SDK uses its own.
        """
        if not self.base_url:
            return None
        root_url = self.base_url.rstrip("/")
        return f"{root_url}/chat/completions"

    def complete(self, completions_kwargs: SmarterDictType) -> ChatCompletion:
        """
        Send a request to the Provider's v1/chat/completions, and return its answer.

        Without a timeout or retries of its own, the request goes through the ``openai`` package's module-level
        client, which is pointed at the Provider before each request, since one prompt may send requests to two
        Providers, e.g. in a side-by-side test. With them, it goes through :meth:`client`.

        :param completions_kwargs: The keyword arguments of ``openai.chat.completions.create()``.
        :returns: The answer.
        :raises openai.OpenAIError: If the Provider rejects or fails the request.
        """
        if self.client_options():
            response = self.client().chat.completions.create(**completions_kwargs)
            return response
        # a custom Provider's host is called through the tool worker (ADR-038): see smarter.apps.backoffice.provider.egress.
        configure_openai_module(self.base_url, self.api_key)
        response = openai.chat.completions.create(**completions_kwargs)
        return response

    def auth_headers(self) -> dict[str, str]:
        """
        Return the bearer token header of OpenAI's api, which most providers accept.

        :returns: ``{"Authorization": "Bearer <api key>"}``, or an empty dictionary when there is no api key.
        """
        headers: dict[str, str] = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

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
        # OpenAI's error code, e.g. context_length_exceeded, which the servers that copy its api often send too.
        code = error.code if isinstance(error, openai.APIError) else None
        overflow = context_overflow_of(status_code, message, code)
        rejection = ProviderRejection(
            status_code=status_code,
            message=message,
            parameter=rejected_parameter(error),
            supported_reasoning_efforts=supported_reasoning_efforts(error),
            rejects_tools_at_reasoning_effort=rejects_tools_at_reasoning_effort(error),
            exceeds_context_window=overflow is not None,
            context_window=overflow.context_window if overflow is not None else None,
        )
        return rejection


__all__ = ["OpenAIChatCompletionsApi"]
