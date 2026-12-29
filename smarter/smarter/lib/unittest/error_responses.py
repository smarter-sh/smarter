"""
Verify that a view reports errors as described in :mod:`smarter.lib.django.http.client_errors`.

A view responds with status 400 and an informative message to an error that the client caused, e.g. a
:class:`~django.core.exceptions.ValidationError`. It responds to any other exception with status 500 and a generic
message, ``An unknown error occurred while ...``, without the text of the exception.

:func:`assert_reports_errors` verifies both cases by patching a call within the view:

.. code-block:: python

    def test_delete_errors(self):
        url = self.url("secret_view", secret_id=self.secret.pk)
        assert_reports_errors(self, lambda: self.client.delete(url), raising(Secret, "delete"))
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from http import HTTPStatus
from typing import Optional
from unittest import TestCase
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.http import HttpResponseBase

from smarter.lib.django.http.client_errors import client_error_message

UNEXPECTED_ERROR_TEXT = "internal detail"
"""The text of the unexpected exception, which the response must not contain."""

UNKNOWN_ERROR_MESSAGE_PREFIX = "An unknown error occurred while"
"""The prefix of the generic error message."""

CLIENT_ERROR_TEXT = "The name is not valid."
"""The message of the default client error, which the response must contain."""

ErrorPatch = Callable[[Exception], AbstractContextManager]
"""A function that receives an exception and returns a context manager in which the view raises it."""


def response_text(response: HttpResponseBase) -> str:
    """
    Return the body of a response as text.

    :param response: The response.
    :returns: The body, or an empty string for a streaming response.
    """
    content: bytes = getattr(response, "content", b"")
    text = content.decode()
    return text


def raising(target: object, attribute: str) -> ErrorPatch:
    """
    Return a function that patches an attribute to raise an exception.

    :param target: The object, class or module that has the attribute, e.g. ``Secret``.
    :param attribute: The name of the attribute, e.g. ``delete``.
    :returns: The function, for the ``patch_error`` parameter of :func:`assert_reports_errors`.
    """

    def patch_error(error: Exception) -> AbstractContextManager:
        """
        Patch the attribute to raise an exception.

        :param error: The exception.
        :returns: The context manager of the patch.
        """
        return patch.object(target, attribute, side_effect=error)

    return patch_error


def assert_reports_errors(
    testcase: TestCase,
    send: Callable[[], HttpResponseBase],
    patch_error: ErrorPatch,
    client_error: Optional[Exception] = None,
) -> None:
    """
    Assert that a view responds with 500 to an unexpected error, and with 400 to a client error.

    The request is sent once for each case. The body of the response is compared as text, so the view may return JSON or
    plain text.

    :param testcase: The test case.
    :param send: A function that sends the request and returns the response.
    :param patch_error: A function that receives an exception and returns a context manager in which the view raises it,
        e.g. ``raising(Secret, "delete")``.
    :param client_error: The client error, by default a ``ValidationError``.
    """
    with testcase.subTest(error="unexpected"):
        with patch_error(RuntimeError(UNEXPECTED_ERROR_TEXT)):
            response = send()
        content = response_text(response)
        testcase.assertEqual(response.status_code, HTTPStatus.INTERNAL_SERVER_ERROR, content[:500])
        testcase.assertNotIn(UNEXPECTED_ERROR_TEXT, content)
        testcase.assertIn(UNKNOWN_ERROR_MESSAGE_PREFIX, content)

    if client_error is None:
        client_error = ValidationError(CLIENT_ERROR_TEXT)
    expected_message = client_error_message(client_error, "")
    with testcase.subTest(error=type(client_error).__name__):
        with patch_error(client_error):
            response = send()
        content = response_text(response)
        testcase.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, content[:500])
        testcase.assertIn(expected_message, content)


__all__ = [
    "CLIENT_ERROR_TEXT",
    "UNEXPECTED_ERROR_TEXT",
    "UNKNOWN_ERROR_MESSAGE_PREFIX",
    "ErrorPatch",
    "assert_reports_errors",
    "raising",
    "response_text",
]
