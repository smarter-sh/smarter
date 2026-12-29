"""
The HTTP headers that a Proxy sends to the provider, and those that it returns to the caller.

The caller's Smarter API key is never forwarded, and the provider's API key, which :func:`forwarded_request_headers`
adds, is never returned.
"""

from typing import Mapping

import httpx
from django.http.response import HttpResponseBase

from smarter.apps.backoffice.proxy.const import (
    DROPPED_REQUEST_HEADERS,
    DROPPED_RESPONSE_HEADERS,
)
from smarter.apps.backoffice.proxy.models import Proxy

PROXY_RESPONSE_HEADER = "X-Smarter-Proxy"
"""A response header with the name of the Proxy that forwarded the request."""


def forwarded_request_headers(proxy: Proxy, headers: Mapping[str, str], api_key: str) -> dict[str, str]:
    """
    Return the headers to send to the provider.

    They are the caller's, without those in :data:`~smarter.apps.backoffice.proxy.const.DROPPED_REQUEST_HEADERS` and
    without the Proxy's auth header; then the Proxy's ``headers``; then the provider's API key.

    :param proxy: The Proxy.
    :param headers: The headers of the caller's request.
    :param api_key: The provider's API key.
    :returns: The headers. They contain the API key, so they never belong in a log entry.
    """
    replaced = {name.lower() for name in proxy.headers or {}} | {proxy.auth_header.lower()}
    retval = {
        name: value
        for name, value in headers.items()
        if name.lower() not in DROPPED_REQUEST_HEADERS and name.lower() not in replaced
    }
    retval.update(proxy.headers or {})
    retval[proxy.auth_header] = proxy.auth_header_value(api_key)
    return retval


def returned_response_headers(proxy: Proxy, headers: httpx.Headers) -> list[tuple[str, str]]:
    """
    Return the provider's response headers for the caller, and the name of the Proxy.

    :param proxy: The Proxy.
    :param headers: The provider's response headers.
    :returns: The headers, without those in :data:`~smarter.apps.backoffice.proxy.const.DROPPED_RESPONSE_HEADERS`,
        followed by :data:`PROXY_RESPONSE_HEADER` with the Proxy's name.
    """
    retval = [(name, value) for name, value in headers.multi_items() if name.lower() not in DROPPED_RESPONSE_HEADERS]
    retval.append((PROXY_RESPONSE_HEADER, proxy.name))
    return retval


def with_content_type(headers: list[tuple[str, str]], content_type: str) -> list[tuple[str, str]]:
    """
    Return response headers with their content type replaced.

    :param headers: The headers.
    :param content_type: The new content type.
    :returns: The headers, without their own content type, followed by the new one.
    """
    retval = []
    for name, value in headers:
        if name.lower() != "content-type":
            retval.append((name, value))
    retval.append(("Content-Type", content_type))
    return retval


def set_headers(response: HttpResponseBase, headers: list[tuple[str, str]]) -> None:
    """
    Set the headers of a response, and join the values of a header that is repeated with commas.

    :param response: The response, which is changed.
    :param headers: The names and values of the headers.
    """
    for name, value in headers:
        if name.lower() in response.headers:
            response.headers[name] = f"{response.headers[name]}, {value}"
        else:
            response.headers[name] = value


__all__ = [
    "PROXY_RESPONSE_HEADER",
    "forwarded_request_headers",
    "returned_response_headers",
    "set_headers",
    "with_content_type",
]
