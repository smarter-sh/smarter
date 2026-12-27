"""
The api of an LLM provider: the translation between Smarter's requests and answers, and the provider's own (ADR-045).

Smarter's conversation format is OpenAI's Chat Completions format: a request is the keyword arguments of
``openai.chat.completions.create()`` (the model, the messages, the tools, the temperature, ...), and an answer is a
``ChatCompletion``. A :class:`ProviderApi` is built for one Provider, and translates between that format and the
Provider's api, e.g. Anthropic's Messages api. It sends the request and does nothing else: every rule of Smarter's,
e.g. a guardrail, a budget or a retry without tools, is the harness's, so that it is the same for every provider.

A Provider's ``api`` field says which api it speaks, and :func:`provider_api_for` builds the api of that kind for it.
Everything that sends a Provider a completion goes through it: the harness, a side-by-side variant, the Provider's
verification, a guardrail's LLM judge and the visitor dossier analyst. A caller that must not wait long, e.g. the
judge, builds its api with a timeout and retries of its own.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from http import HTTPStatus
from typing import Optional

from django.utils.module_loading import import_string
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.provider.models import Provider, ProviderApis
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.typing import SmarterDictType


@dataclass(frozen=True)
class ProviderRejection:
    """
    A provider's error, as Smarter describes it, whatever the api: what the client is told, and what was rejected.

    The harness answers the prompt with the status and the message, and learns from what was rejected, e.g. it sends
    the request again without a temperature that the model rejected.
    """

    status_code: int
    """
    The HTTP status that the client gets.

    It is the provider's own, e.g. 400 or 404, or else 502 for a provider that can't be reached and 504 for one that
    doesn't answer in time.
    """

    message: str
    """The provider's own error message, e.g. "The model `gpt-9` does not exist"."""

    parameter: Optional[str] = None
    """The request's parameter that the provider rejected, e.g. ``temperature`` or ``tools``, if it names one."""

    supported_reasoning_efforts: Optional[tuple[str, ...]] = None
    """
    The reasoning efforts that the model accepts, when it rejected the request's.

    It is an empty tuple for a model that doesn't reason, and None when the error isn't about the reasoning effort's
    value.
    """

    rejects_tools_at_reasoning_effort: bool = False
    """
    Whether the model rejected the request's tools because of its reasoning effort.

    A reasoning effort of ``none`` fixes it.
    """

    exceeds_context_window: bool = False
    """Whether the request was longer than the model's context window, which a compacted conversation fixes.

    See :mod:`~.context_overflow` and
    :mod:`~smarter.apps.backoffice.harness.base.compaction`.
    """

    context_window: Optional[int] = None
    """The model's context window, in tokens, when the provider's message names it, e.g. 200000; otherwise None."""

    @property
    def is_bad_request(self) -> bool:
        """Whether the provider rejected the request as invalid (400), which a changed request may fix."""
        return self.status_code == HTTPStatus.BAD_REQUEST.value

    @property
    def is_client_error(self) -> bool:
        """Whether the error is the request's (4xx), e.g. a model that doesn't exist, rather than Smarter's."""
        is_4xx = HTTPStatus.BAD_REQUEST.value <= self.status_code < HTTPStatus.INTERNAL_SERVER_ERROR.value
        return is_4xx


class ProviderApi(ABC):
    """
    The api of one Provider: it sends Smarter's requests, in the Chat Completions format, in the Provider's own.

    :param base_url: The Provider's base url.
    :param api_key: The Provider's api key, or None for a provider that needs none.
    :param timeout: How long one request may take, in seconds, or None for the SDK's default.
    :param max_retries: How many times a failed request is sent again, or None for the SDK's default.

    **Example usage**::

        api = provider_api_for(provider)
        response = api.complete({"model": "gpt-5", "messages": [user_message("Hello.")]})
    """

    def __init__(
        self,
        base_url: Optional[str],
        api_key: Optional[str],
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ):
        self.base_url = base_url
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries

    def client_options(self) -> SmarterDictType:
        """
        Return the options of the api's SDK client that the caller set: its timeout and its retries.

        Both vendors' SDKs take them by these names. An option that the caller left as None isn't returned, so that
        the SDK keeps its default, e.g. a ``timeout`` of None would mean no timeout at all.

        :returns: ``timeout`` and ``max_retries``, each only when it is set.
        """
        options: SmarterDictType = {}
        if self.timeout is not None:
            options["timeout"] = self.timeout
        if self.max_retries is not None:
            options["max_retries"] = self.max_retries
        return options

    @property
    @abstractmethod
    def request_url(self) -> Optional[str]:
        """
        Return the url that :meth:`complete` sends its requests to, to show to a person.

        :returns: The url, or None without a base url, when the SDK uses its own.
        """

    @abstractmethod
    def complete(self, completions_kwargs: SmarterDictType) -> ChatCompletion:
        """
        Send a request to the provider, and return its answer.

        :param completions_kwargs: The request: the keyword arguments of ``openai.chat.completions.create()``.
        :returns: The answer, translated into a ``ChatCompletion``.
        :raises Exception: The provider's own error, which :meth:`rejection_of` describes.
        """

    @abstractmethod
    def request_body(self, completions_kwargs: SmarterDictType) -> SmarterDictType:
        """
        Return the JSON body that :meth:`complete` sends the provider for a request (ADR-044).

        :param completions_kwargs: The request: the keyword arguments of ``openai.chat.completions.create()``.
        :returns: The body, which ``curl`` can send to the provider's api with only its url and api key added.
        """

    @abstractmethod
    def auth_headers(self) -> dict[str, str]:
        """
        Return the headers that authenticate a request to the provider's api with :attr:`api_key`.

        A request that Smarter sends without the api's SDK uses them, e.g. the GET with which a Provider's
        verification checks that its api answers and accepts its key.

        :returns: The headers, or an empty dictionary when there is no api key.
        """

    @abstractmethod
    def rejection_of(self, error: BaseException) -> Optional[ProviderRejection]:
        """
        Describe an error that :meth:`complete` raised.

        :param error: The error.
        :returns: Its description, or None if it isn't the provider's, or its client's, error.
        """


OPENAI_CHAT_COMPLETIONS = ProviderApis.OPENAI_CHAT_COMPLETIONS.value
"""The api of OpenAI's v1/chat/completions, which most providers offer, and every Provider speaks by default."""

ANTHROPIC_MESSAGES = ProviderApis.ANTHROPIC_MESSAGES.value
"""The api of Anthropic's v1/messages."""

PROVIDER_APIS: dict[str, str] = {
    OPENAI_CHAT_COMPLETIONS: (
        "smarter.apps.backoffice.provider.services.text_completion.apis.openai.OpenAIChatCompletionsApi"
    ),
    ANTHROPIC_MESSAGES: (
        "smarter.apps.backoffice.provider.services.text_completion.apis.anthropic.AnthropicMessagesApi"
    ),
}
"""Each api that a Provider may speak, by its name, and the dotted path of its :class:`ProviderApi` class.

The classes are imported only when they are used, so that this package imports no vendor's package.
"""


def provider_api_class(api: str) -> type[ProviderApi]:
    """
    Return the :class:`ProviderApi` class of an api.

    :param api: The api's name, e.g. :data:`OPENAI_CHAT_COMPLETIONS`.
    :returns: The class.
    :raises SmarterConfigurationError: If Smarter has no translation for the api.
    """
    dotted_path = PROVIDER_APIS.get(api)
    if dotted_path is None:
        raise SmarterConfigurationError(f"Smarter does not speak the api '{api}'. It speaks: {sorted(PROVIDER_APIS)}.")
    api_class = import_string(dotted_path)
    return api_class


def build_provider_api(
    api: str,
    base_url: Optional[str],
    api_key: Optional[str],
    timeout: Optional[float] = None,
    max_retries: Optional[int] = None,
) -> ProviderApi:
    """
    Return an api, built for a provider's url and api key.

    :param api: The name of the api that the provider speaks, a
        :class:`~smarter.apps.backoffice.provider.models.ProviderApis`.
    :param base_url: The provider's base url.
    :param api_key: The provider's api key.
    :param timeout: How long one request may take, in seconds, or None for the SDK's default.
    :param max_retries: How many times a failed request is sent again, or None for the SDK's default.
    :returns: The api.
    :raises SmarterConfigurationError: If Smarter has no translation for the api.
    """
    api_class = provider_api_class(api)
    provider_api = api_class(base_url, api_key, timeout=timeout, max_retries=max_retries)
    return provider_api


def provider_api_for(
    provider: Provider,
    timeout: Optional[float] = None,
    max_retries: Optional[int] = None,
) -> ProviderApi:
    """
    Return the api of a Provider: the one that its ``api`` field names, built for its url and api key.

    :param provider: The Provider.
    :param timeout: How long one request may take, in seconds, or None for the SDK's default.
    :param max_retries: How many times a failed request is sent again, or None for the SDK's default.
    :returns: The api.
    :raises SmarterConfigurationError: If Smarter has no translation for the Provider's api.
    """
    api_key = None
    if provider.api_key is not None:
        api_key = provider.api_key.get_secret()
    # an empty base url means the SDK's own, e.g. OpenAI's, as it always has for a Provider.
    base_url = provider.base_url or None
    provider_api = build_provider_api(
        provider.api,
        base_url,
        api_key,
        timeout=timeout,
        max_retries=max_retries,
    )
    return provider_api


__all__ = [
    "ANTHROPIC_MESSAGES",
    "OPENAI_CHAT_COMPLETIONS",
    "PROVIDER_APIS",
    "ProviderApi",
    "ProviderRejection",
    "build_provider_api",
    "provider_api_class",
    "provider_api_for",
]
