"""
Narrow the types of values in unit tests.

Type checkers also analyze the unit tests, and report operations that aren't valid for every type that a value may have,
e.g. ``body["data"]`` for a JSON value. The functions in this module return their argument with a narrower type, or
raise an ``AssertionError`` if it has another type:

.. code-block:: python

    from smarter.lib.unittest.narrowing import http_response, json_object

    data = json_object(response.json())["data"]
    self.assertEqual(http_response(middleware(request)).content, b"ok")

For Optional values, use ``assert value is not None`` or :func:`smarter.lib.typing.required`.
"""

from typing import Any

from django.http import HttpResponse

from smarter.lib.typing import SmarterDictType


def json_object(value: object, name: str = "value") -> SmarterDictType:
    """
    Return a JSON value as a dict.

    :param value: The value, e.g. a parsed response body.
    :param name: The name of the value, for the error message.
    :returns: The value.
    :raises AssertionError: If the value isn't a dict.
    """
    if not isinstance(value, dict):
        raise AssertionError(f"{name} is not a JSON object, but {type(value).__name__}: {str(value)[:200]}")
    return value


def json_list(value: object, name: str = "value") -> list[Any]:
    """
    Return a JSON value as a list.

    :param value: The value.
    :param name: The name of the value, for the error message.
    :returns: The value.
    :raises AssertionError: If the value isn't a list.
    """
    if not isinstance(value, list):
        raise AssertionError(f"{name} is not a JSON array, but {type(value).__name__}: {str(value)[:200]}")
    return value


def http_response(response: object) -> HttpResponse:
    """
    Return a response as an ``HttpResponse``.

    Views and middleware are annotated to return an ``HttpResponseBase`` or an awaitable, neither of which has a
    ``content`` attribute.

    :param response: The response.
    :returns: The response.
    :raises AssertionError: If the response isn't an ``HttpResponse``, e.g. because it is a streaming response.
    """
    if not isinstance(response, HttpResponse):
        raise AssertionError(f"the response is not an HttpResponse, but {type(response).__name__}")
    return response


__all__ = ["http_response", "json_list", "json_object"]
