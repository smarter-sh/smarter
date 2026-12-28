"""
The exceptions that are caused by invalid client requests, and the messages that can safely be returned for them.

A view must not include the text of an arbitrary exception in its response, since it can disclose implementation
details. For example, a database error contains the names of tables, columns and constraints:
``(1062, "Duplicate entry 'x-5' for key 'unique_name_user_profile'")``. CodeQL reports such responses as
``py/stack-trace-exposure``.

Views therefore handle exceptions in two steps:

1. ``except CLIENT_ERROR_TYPES``: errors that the client can correct, e.g. the
   :class:`~django.core.exceptions.ValidationError` that ``full_clean()`` raises for an invalid name. The view logs a
   warning and responds with ``400`` and the message from :func:`client_error_message`.
2. ``except Exception``: all other errors, which are server errors. The view logs the error with its stack trace, and
   responds with ``500`` and a fixed message.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError, RestrictedError
from rest_framework.exceptions import ParseError, UnsupportedMediaType

from smarter.common.exceptions import (
    SmarterBusinessRuleViolationError,
    SmarterValueError,
)
from smarter.lib.manifest.exceptions import SAMBadRequestError, SAMValidationError

SMARTER_CLIENT_ERROR_TYPES = (
    SmarterValueError,
    SmarterBusinessRuleViolationError,
    SAMValidationError,
    SAMBadRequestError,
)
"""The Smarter exceptions whose messages are intended for the client."""

CLIENT_ERROR_TYPES = (
    ValidationError,
    IntegrityError,
    ProtectedError,
    RestrictedError,
) + SMARTER_CLIENT_ERROR_TYPES
"""
The exceptions that are caused by a client request, and that the client can correct.

- :class:`~django.core.exceptions.ValidationError`: a value is invalid.
- :class:`~django.db.IntegrityError`: the change conflicts with an existing row, e.g. a resource with the same name.
- :class:`~django.db.models.ProtectedError` and :class:`~django.db.models.RestrictedError`: the resource can't be
  deleted because other resources refer to it.
- :data:`SMARTER_CLIENT_ERROR_TYPES`: a value, a business rule or a manifest is invalid.
"""

REQUEST_DATA_ERROR_TYPES = CLIENT_ERROR_TYPES + (ParseError, UnsupportedMediaType, TypeError, ValueError)
"""
The exceptions that can occur when a request body is parsed and a model instance is created from it.

In addition to :data:`CLIENT_ERROR_TYPES`, they include :class:`~rest_framework.exceptions.ParseError` and
:class:`~rest_framework.exceptions.UnsupportedMediaType` for a body that can't be parsed, :class:`TypeError` for an
unknown field, and :class:`ValueError` (including :class:`json.JSONDecodeError`) for a value of the wrong type.

Use these types only for code that processes client data. Elsewhere, a :class:`TypeError` or :class:`ValueError`
indicates a bug, for which the response must be ``500``.
"""

INTEGRITY_ERROR_MESSAGE = "The change conflicts with an existing resource, e.g. one with the same name."
"""The message for an :class:`~django.db.IntegrityError`, whose own text contains the names of tables and keys."""

PROTECTED_ERROR_MESSAGE = "Other resources still refer to this one, so it cannot be deleted."
"""The message for a :class:`~django.db.models.ProtectedError` or :class:`~django.db.models.RestrictedError`."""


def client_error_message(e: Exception, fallback: str) -> str:
    """
    Return a message for an exception that can safely be sent to the client.

    - For a :class:`~django.core.exceptions.ValidationError`, its messages, separated by spaces.
    - For a :class:`~django.db.models.ProtectedError` or :class:`~django.db.models.RestrictedError`,
      :data:`PROTECTED_ERROR_MESSAGE`.
    - For any other :class:`~django.db.IntegrityError`, :data:`INTEGRITY_ERROR_MESSAGE`.
    - For one of the :data:`SMARTER_CLIENT_ERROR_TYPES`, its message, without the prefix that ``str()`` adds.
    - For any other exception, ``fallback``, since its text can disclose implementation details.

    The caller is responsible for logging the exception.

    :param e: The exception.
    :param fallback: The default message, e.g. ``"An error occurred while renaming the Secret."``
    :returns: The message.

    **Example:**

    .. code-block:: python

        except CLIENT_ERROR_TYPES as e:
            logger.warning("could not rename secret %s: %s", secret_id, e)
            message = client_error_message(e, "An error occurred while renaming the Secret.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("could not rename secret %s", secret_id, exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while renaming the Secret."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
    """
    if isinstance(e, ValidationError):
        messages = e.messages
        message = " ".join(messages)
        return message
    # ProtectedError and RestrictedError are IntegrityErrors, so they are checked first.
    if isinstance(e, (ProtectedError, RestrictedError)):
        return PROTECTED_ERROR_MESSAGE
    if isinstance(e, IntegrityError):
        return INTEGRITY_ERROR_MESSAGE
    if isinstance(e, SMARTER_CLIENT_ERROR_TYPES):
        return e.message
    return fallback


__all__ = [
    "CLIENT_ERROR_TYPES",
    "INTEGRITY_ERROR_MESSAGE",
    "PROTECTED_ERROR_MESSAGE",
    "REQUEST_DATA_ERROR_TYPES",
    "SMARTER_CLIENT_ERROR_TYPES",
    "client_error_message",
]
