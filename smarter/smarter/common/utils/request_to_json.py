"""Conversion of Django requests to dictionaries."""

from typing import Any, Optional, TypedDict, Union

from django.core.handlers.asgi import ASGIRequest
from django.http import HttpRequest

from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


class RequestData(TypedDict):
    """The method, url and JSON body of a request."""

    method: str
    url: str
    body: Optional[Union[SmarterDictType, list[Any]]]


def request_to_json(
    request: ASGIRequest | SmarterDictType | list,
) -> Union[RequestData, ASGIRequest, SmarterDictType, list]:
    """
    Return the method, url and JSON body of a request.

    The body is None if it is empty or isn't valid JSON. If the body is a JSON string that itself contains JSON, the
    inner document is returned.

    :param request: The request. A dictionary or list is returned unchanged.
    :returns: The request's data.
    :raises SmarterValueError: If the value has any other type.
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
