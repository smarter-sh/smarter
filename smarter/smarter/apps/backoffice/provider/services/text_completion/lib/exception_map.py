"""
Mapping of exceptions to HTTP status codes and error types for prompt providers.

This is used in the main try block of harness() to map exceptions to
HTTP status codes and error types.
"""

from http import HTTPStatus

import openai

from smarter.common.exceptions import (
    SmarterConfigurationError,
    SmarterIlligalInvocationError,
    SmarterValueError,
)
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

# 1.) EXCEPTION_MAP: A dictionary that maps exceptions to HTTP status codes and error types.
# Base exception map for prompt providers. This maps internally raised exceptions to HTTP status codes.
BASE_EXCEPTION_MAP = {
    SmarterValueError: (HTTPStatus.BAD_REQUEST.value, "BadRequest"),
    SmarterConfigurationError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    SmarterIlligalInvocationError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    ValueError: (HTTPStatus.BAD_REQUEST.value, "BadRequest"),
    TypeError: (HTTPStatus.BAD_REQUEST.value, "BadRequest"),
    NotImplementedError: (HTTPStatus.BAD_REQUEST.value, "BadRequest"),
    Exception: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
}

PROVIDER_EXCEPTION_MAP = {
    openai.APIError: (HTTPStatus.BAD_REQUEST.value, "BadRequestError"),
    openai.OpenAIError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    openai.ConflictError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    openai.NotFoundError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    openai.APIStatusError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    openai.RateLimitError: (HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "InternalServerError"),
    openai.APITimeoutError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    openai.BadRequestError: (HTTPStatus.BAD_REQUEST.value, "BadRequestError"),
    openai.APIConnectionError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    openai.AuthenticationError: (HTTPStatus.UNAUTHORIZED.value, "UnauthorizedError"),
    openai.InternalServerError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    openai.PermissionDeniedError: (HTTPStatus.UNAUTHORIZED.value, "UnauthorizedError"),
    openai.LengthFinishReasonError: (HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "RequestEntityTooLargeError"),
    openai.UnprocessableEntityError: (HTTPStatus.BAD_REQUEST.value, "BadRequestError"),
    openai.APIResponseValidationError: (HTTPStatus.BAD_REQUEST.value, "BadRequestError"),
    openai.ContentFilterFinishReasonError: (HTTPStatus.BAD_REQUEST.value, "BadRequestError"),
}
"""Maps the openai client's exceptions, the LLM provider's errors, to HTTP status codes and error types."""

EXCEPTION_MAP = {**BASE_EXCEPTION_MAP, **PROVIDER_EXCEPTION_MAP}
"""Used in the main try block of harness() to map exceptions to HTTP status codes and error types."""


def provider_error_message(e: openai.APIStatusError) -> str:
    """The error message in the LLM provider's response, e.g. "The model `gpt-9` does not exist"."""
    body = e.body
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
        if isinstance(body.get("message"), str):
            return body["message"]
    return e.message


def status_by_class(e: BaseException, exception_map: dict) -> int:
    """
    The HTTP status of the exception's class, or of its nearest base class, in an exception map.

    :param e: The exception.
    :param exception_map: :data:`BASE_EXCEPTION_MAP` or :data:`PROVIDER_EXCEPTION_MAP`.
    :returns: The status, or 500 if neither the class nor a base class is mapped.
    """
    for cls in type(e).__mro__:
        if cls in exception_map:
            status = int(exception_map[cls][0])
            return status
    return HTTPStatus.INTERNAL_SERVER_ERROR.value


def provider_error_status_and_message(e: openai.OpenAIError) -> tuple[int, str]:
    """
    The HTTP status and the error message of a prompt that the LLM provider, or the openai client, failed.

    An error response from the LLM provider, e.g. a 400 or a 404 from api.openai.com, keeps the
    provider's status and message, so that the client sees what the provider said. A provider that
    doesn't answer in time is a 504, and one that can't be reached a 502. Any other error of the
    openai client is mapped by its class in :data:`PROVIDER_EXCEPTION_MAP`.

    :param e: The openai client's exception.
    :returns: The HTTP status and the error message.
    """
    if isinstance(e, openai.APIStatusError):
        return int(e.status_code), provider_error_message(e)
    if isinstance(e, openai.APITimeoutError):
        return HTTPStatus.GATEWAY_TIMEOUT.value, f"The LLM provider did not respond in time: {e}"
    if isinstance(e, openai.APIConnectionError):
        return HTTPStatus.BAD_GATEWAY.value, f"Could not connect to the LLM provider: {e}"
    status = status_by_class(e, PROVIDER_EXCEPTION_MAP)
    return status, str(e)


def exception_status_and_message(e: BaseException) -> tuple[int, str]:
    """
    The HTTP status and the error message of a prompt that raised the exception.

    An error of the LLM provider, or of the openai client, is described by
    :func:`provider_error_status_and_message`. Any other exception, i.e. Smarter's own, is mapped by
    its class, including its base classes, in :data:`BASE_EXCEPTION_MAP`.

    :param e: The exception.
    :returns: The HTTP status and the error message.
    """
    if isinstance(e, openai.OpenAIError):
        return provider_error_status_and_message(e)
    status = status_by_class(e, BASE_EXCEPTION_MAP)
    return status, str(e)


__all__ = [
    "BASE_EXCEPTION_MAP",
    "EXCEPTION_MAP",
    "PROVIDER_EXCEPTION_MAP",
    "exception_status_and_message",
    "provider_error_status_and_message",
]
