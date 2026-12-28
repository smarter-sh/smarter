"""
The HTTP status and the message that a client gets when its prompt fails with an exception.

:func:`exception_status_and_message` answers for any exception. The harness calls it for an exception that its
Provider's api doesn't recognize as a rejection (:mod:`smarter.apps.backoffice.harness.lifecycle.failures`). It
distinguishes:

- an error of the LLM provider, or of the ``openai`` package, which :func:`provider_error_status_and_message` describes
  with the provider's own status and message;
- any other exception, whose status is that of its class, or of the nearest base class, in :data:`BASE_EXCEPTION_MAP`.

.. code-block:: python

    exception_status_and_message(ValueError("no model"))  # (400, "no model")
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


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the PROMPT_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

BASE_EXCEPTION_MAP = {
    SmarterValueError: (HTTPStatus.BAD_REQUEST.value, "BadRequest"),
    SmarterConfigurationError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    SmarterIlligalInvocationError: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
    ValueError: (HTTPStatus.BAD_REQUEST.value, "BadRequest"),
    TypeError: (HTTPStatus.BAD_REQUEST.value, "BadRequest"),
    NotImplementedError: (HTTPStatus.BAD_REQUEST.value, "BadRequest"),
    Exception: (HTTPStatus.INTERNAL_SERVER_ERROR.value, "InternalServerError"),
}
"""
Each class of exception that Smarter itself raises, with its HTTP status and the name of the error.

``Exception`` is the last resort, a 500: :func:`status_by_class` looks for the exception's own class first, then for
each of its base classes.
"""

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
"""Each class of exception of the ``openai`` package, with its HTTP status and the name of the error."""

EXCEPTION_MAP = {**BASE_EXCEPTION_MAP, **PROVIDER_EXCEPTION_MAP}
"""Both maps in one: :data:`BASE_EXCEPTION_MAP` and :data:`PROVIDER_EXCEPTION_MAP`."""


def provider_error_message(e: openai.APIStatusError) -> str:
    """
    Return the message in the LLM provider's error response, e.g. ``The model gpt-9 does not exist``.

    Most providers put it in ``error.message``, as OpenAI does, and some in ``message``.

    :param e: The openai client's exception.
    :returns: The provider's message, or the exception's own if the response has none.
    """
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
