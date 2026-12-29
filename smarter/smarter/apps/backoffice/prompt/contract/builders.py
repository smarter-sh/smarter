"""
Builders of the Smarter Chat api contract's responses.

The configuration view builds a :class:`~.models.PromptChatApiConfig`, whose methods derive its responses.
These functions serve both views, and turn a prompt's result into what the client receives:

- :func:`requested_contract` reads the version of the contract that the client asked for.
- :func:`without_diagnostics` removes the complete LLM requests and responses from a prompt's result.
- :func:`prompt_result_v2` turns a prompt's result into version 2.
- :func:`chat_error_response` is the one error response of both apis.
"""

from http import HTTPStatus
from typing import Any, Optional

from django.http import HttpRequest

from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.http import SmarterJournaledJsonErrorResponse
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .const import (
    CAPABILITIES_HEADER,
    CHAT_CONTRACT_V1,
    CHAT_CONTRACT_V1_CAPABILITY,
    CHAT_CONTRACT_V2,
    CHAT_CONTRACT_V2_CAPABILITY,
    CLIENT_HEADER,
    CONTENT_CHOICES_CAPABILITY,
    DEFAULT_CHAT_CONTRACT,
    DIAGNOSTIC_COMPLETION_KEYS,
    DIAGNOSTIC_COMPLETION_TOP_KEYS,
    LEGACY_CHAT_CLIENT,
)
from .models import (
    PromptChatApiCompletion,
    PromptChatApiErrorBody,
    PromptChatApiPromptResult,
)

SMARTER_KEY = "smarter"
"""The key of Smarter's additions to a completion."""


class PromptChatApiError(Exception):
    """
    The base class of the errors that the configuration and prompt apis return.

    The message is returned to the client, so it never contains internal details.

    :param message: What went wrong, for the person who reads it.
    """

    status: int = HTTPStatus.INTERNAL_SERVER_ERROR.value
    """The HTTP status of the response."""

    def __init__(self, message: str):
        """
        Initialize the error.

        :param message: What went wrong, for the person who reads it.
        """
        super().__init__(message)
        self.message = message


class PromptChatApiBadRequestError(PromptChatApiError):
    """The request is malformed, e.g. a prompt without a body."""

    status = HTTPStatus.BAD_REQUEST.value


class PromptChatApiNotFoundError(PromptChatApiError):
    """The LLMClient doesn't exist, or the client may not use it."""

    status = HTTPStatus.NOT_FOUND.value


class PromptChatApiForbiddenError(PromptChatApiError):
    """The LLMClient requires authentication, and the client didn't provide it."""

    status = HTTPStatus.FORBIDDEN.value


class PromptChatApiNotReadyError(PromptChatApiError):
    """The LLMClient exists, but can't be initialized."""

    status = HTTPStatus.BAD_REQUEST.value


class PromptChatApiLLMProviderError(PromptChatApiError):
    """The LLM provider rejected the prompt."""


class PromptChatApiInternalError(PromptChatApiError):
    """An unexpected error.

    Its details are logged, never returned.
    """


def requested_capabilities(request: HttpRequest) -> set[str]:
    """
    Return the capabilities that the client lists in its ``X-Smarter-Capabilities`` header.

    :param request: The request.
    :returns: The capabilities, in lower case.
    """
    capabilities = str(request.META.get(CAPABILITIES_HEADER, "") or "")
    requested = {capability.strip().lower() for capability in capabilities.split(",")}
    return requested


def displays_content_choices(request: HttpRequest) -> bool:
    """
    Return whether the client can display the LLM's questions that have options to pick from.

    :param request: The prompt api's request.
    :returns: True if its ``X-Smarter-Capabilities`` header lists ``content-choices``.
    """
    capabilities = requested_capabilities(request)
    return CONTENT_CHOICES_CAPABILITY in capabilities


def requested_contract(request: Optional[HttpRequest]) -> int:
    """
    Return the version of the contract that the client receives.

    :param request: The configuration or prompt api's request.
    :returns: :data:`~.const.CHAT_CONTRACT_V2`, the default, unless the ``X-Smarter-Capabilities`` header lists
        ``chat-contract-v1`` (and not ``chat-contract-v2``), or the client is a version of Smarter Chat that lists no
        contract capability, which reads version 1 only.
    """
    if request is None:
        return DEFAULT_CHAT_CONTRACT
    requested = requested_capabilities(request)
    if CHAT_CONTRACT_V2_CAPABILITY in requested:
        return CHAT_CONTRACT_V2
    if CHAT_CONTRACT_V1_CAPABILITY in requested:
        return CHAT_CONTRACT_V1
    if str(request.META.get(CLIENT_HEADER, "") or "").strip().lower() == LEGACY_CHAT_CLIENT:
        return CHAT_CONTRACT_V1
    return DEFAULT_CHAT_CONTRACT


def chat_error_response(
    request: HttpRequest,
    error: PromptChatApiError,
    thing: SmarterJournalThings,
    command: SmarterJournalCliCommands,
) -> SmarterJournaledJsonErrorResponse:
    """
    Return the error response of the configuration and prompt apis.

    It is a :class:`~.models.PromptChatApiErrorResponse`, the same shape in both versions of the contract, without a
    stack trace.

    :param request: The api's request.
    :param error: The error, whose class name, message and status the response describes.
    :param thing: The journal's thing.
    :param command: The journal's command.
    :returns: The error response.
    """
    return SmarterJournaledJsonErrorResponse(
        request=request,
        e=error,
        thing=thing,
        command=command,
        description=error.message,
        status=error.status,
        include_stack_trace=False,
    )


def _parse_body(response: SmarterDictType) -> Optional[SmarterDictType]:
    """
    Return the parsed ``body`` of a prompt's Lambda style result.

    :param response: The result.
    :returns: The body, or None if it is missing, or isn't a JSON object.
    """
    body = response.get("body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            return None
    return body if isinstance(body, dict) else None


def _completion_without_diagnostics(completion: Any) -> Any:
    """
    Return a completion without its ``metadata`` and the diagnostic keys of its ``smarter`` object.

    :param completion: The completion.
    :returns: The completion. A value that isn't a dictionary is returned as is.
    """
    if not isinstance(completion, dict):
        return completion
    completion = {key: value for key, value in completion.items() if key not in DIAGNOSTIC_COMPLETION_TOP_KEYS}
    if not isinstance(completion.get(SMARTER_KEY), dict):
        return completion
    smarter = {key: value for key, value in completion[SMARTER_KEY].items() if key not in DIAGNOSTIC_COMPLETION_KEYS}
    return {**completion, SMARTER_KEY: smarter}


def without_diagnostics(response: Any) -> Any:
    """
    Return a prompt's result without the complete requests to and responses from the LLM.

    The provider adds them to the completion's ``smarter`` object, as :data:`~.const.DIAGNOSTIC_COMPLETION_KEYS`, for
    the ``smarter`` cli. They include the system prompt and every tool result, so a browser never receives them. Nor
    does it receive the completion's ``metadata`` (:data:`~.const.DIAGNOSTIC_COMPLETION_TOP_KEYS`), whose tool calls
    describe each plugin with its owner's profile.

    :param response: A prompt's Lambda style result, as the provider's handler returns it.
    :returns: The result, with its body re-serialized without the diagnostic keys. Anything that isn't a Lambda style
        result is returned as is.
    """
    if not isinstance(response, dict):
        return response
    body = _parse_body(response)
    if body is None:
        return response
    if isinstance(body.get("error"), dict) and "response" in body:
        body = {**body, "response": _completion_without_diagnostics(body["response"])}
    else:
        body = _completion_without_diagnostics(body)
    return {**response, "body": json.dumps(body)}


def prompt_result_v2(response: Any) -> tuple[SmarterDictType, Optional[SmarterDictType], int]:
    """
    Return a prompt's result in version 2 of the contract.

    :param response: A prompt's Lambda style result, as the provider's handler returns it.
    :returns: The response's ``data`` (a :class:`~.models.PromptChatApiPromptResult`), its ``error`` (a
        :class:`~.models.PromptChatApiErrorBody`, or None if the prompt succeeded), and its http status.
    """
    response = response if isinstance(response, dict) else {}
    status = int(response.get("statusCode") or HTTPStatus.OK.value)
    body = _parse_body(response) or {}
    provider_error = body.get("error") if isinstance(body.get("error"), dict) else None
    completion = body.get("response") if provider_error else body
    completion = _completion_without_diagnostics(completion) if isinstance(completion, dict) else {}
    smarter_value = completion.get(SMARTER_KEY)
    smarter = smarter_value if isinstance(smarter_value, dict) else {}

    error: Optional[SmarterDictType] = None
    if provider_error or status != HTTPStatus.OK.value:
        description = str((provider_error or {}).get("message") or f"The prompt failed with http status {status}.")
        error = PromptChatApiErrorBody(
            errorClass=PromptChatApiLLMProviderError.__name__, description=description, status=status
        ).model_dump()

    result = PromptChatApiPromptResult(
        status=status,
        messages=smarter.get("messages") or [],
        completion=PromptChatApiCompletion.model_validate(completion) if completion else None,
        plugins=smarter.get("plugins") or [],
        tools=smarter.get("tools") or [],
        confirmation=smarter.get("confirmation"),
        smarter_content_choice=smarter.get("smarter_content_choice"),
        smarter_interview=smarter.get("smarter_interview"),
        smarter_experiment=smarter.get("smarter_experiment"),
        smarter_provider_request=smarter.get("smarter_provider_request"),
    )
    return result.model_dump(mode="json"), error, status


__all__ = [
    "PromptChatApiError",
    "PromptChatApiBadRequestError",
    "PromptChatApiForbiddenError",
    "PromptChatApiInternalError",
    "PromptChatApiLLMProviderError",
    "PromptChatApiNotFoundError",
    "PromptChatApiNotReadyError",
    "chat_error_response",
    "prompt_result_v2",
    "requested_contract",
    "without_diagnostics",
]
