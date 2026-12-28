"""
Convert a Django request to a dictionary that can be logged as JSON.

A Django request can't be serialized directly. :func:`request_to_json` extracts the parts that explain what a client
asked for: the HTTP method, the url and the body. The receivers in :mod:`smarter.apps.backoffice.harness.receivers` use
it to log each prompt, which the web console displays in its Server Logs window.

Headers and cookies are omitted, because they contain credentials. The body isn't filtered, and contains the user's
conversation in the case of a prompt, so it should be logged only at DEBUG level. The journal uses
:mod:`smarter.lib.django.http.serializers` instead, which removes sensitive data.
"""

from typing import Any, Optional, TypedDict, Union

from django.core.handlers.asgi import ASGIRequest
from django.http import HttpRequest

from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


class RequestData(TypedDict):
    """
    The method, url and body of a request, as :func:`request_to_json` returns them.

    It is a ``TypedDict``, so its instances are ordinary dictionaries that can be serialized as JSON.
    """

    method: str
    """The HTTP method, e.g. ``POST``."""

    url: str
    """The absolute url, including the query string."""

    body: Optional[Union[SmarterDictType, list[Any]]]
    """The parsed JSON body, or None if the request has none."""


def request_to_json(
    request: ASGIRequest | SmarterDictType | list,
) -> Union[RequestData, ASGIRequest, SmarterDictType, list]:
    """
    Extract the method, url and JSON body of a request.

    .. code-block:: python

        request_to_json(request)
        # {"method": "POST", "url": "https://example.com/chat/", "body": {"messages": [...]}}

    Some clients encode the body twice, so that it is a JSON string that contains a JSON document. In this case, the
    inner document is returned.

    :param request: A Django request. A dictionary or list, e.g. a request that was already converted, is returned
        unchanged.
    :returns: The data of the request. Its ``body`` is None if the body is empty or isn't valid JSON.
    :raises SmarterValueError: If the value is neither a request, a dictionary nor a list.
    """

    # any Django request: ASGIRequest in production, WSGIRequest under the test client and runserver
    if isinstance(request, HttpRequest):
        body_str = request.body.decode("utf-8") if request.body else None
        body_json = None
        if body_str:
            try:
                parsed = json.loads(body_str)
                if isinstance(parsed, str):
                    body_json = json.loads(parsed)
                else:
                    body_json = parsed
            except (json.JSONDecodeError, TypeError):
                body_json = None

        return {
            "method": request.method,
            "url": request.build_absolute_uri(),
            "body": body_json,
        }
    elif isinstance(request, (dict, list)):
        return request

    raise SmarterValueError(f"Unsupported request type: {type(request)}. Expected HttpRequest, dict, or list.")


__all__ = ["RequestData", "request_to_json"]
