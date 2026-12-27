"""Authentication status of Django and Django REST Framework requests."""

import random
from typing import TYPE_CHECKING, Optional, Union

from smarter.common.const import SMARTER_IS_INTERNAL_API_REQUEST
from smarter.lib import logging

if TYPE_CHECKING:
    from django.core.handlers.asgi import ASGIRequest
    from django.http import HttpRequest
    from rest_framework.request import Request

logger = logging.getSmarterLogger(__name__)
RequestType = Union["HttpRequest", "Request", "ASGIRequest"]


def is_authenticated_request(request: Optional[RequestType]) -> bool:
    """
    Return whether the user of a request is authenticated.

    The result is cached for each combination of method, path and username.

    :param request: The request, or None.
    :returns: True if ``request.user.is_authenticated`` is True. False if it isn't, or if the value isn't a request or
        has no user.
    """
    # pylint: disable=import-outside-toplevel
    from cache_results import cache_results

    cache_key = _is_authenticated_request_cache_key(request)

    @cache_results(cache_key=cache_key)
    def cached_is_authenticated_request() -> bool:
        return _check_is_authenticated_request(request)

    return cached_is_authenticated_request()


def _is_authenticated_request_cache_key(request: Optional[RequestType]) -> str:
    """
    Return the cache key for :func:`is_authenticated_request`.

    A value that isn't a request gets a random key, so that its result isn't reused.

    :param request: The request, or None.
    :returns: The cache key.
    """
    # pylint: disable=import-outside-toplevel
    from django.core.handlers.asgi import ASGIRequest
    from django.http import HttpRequest
    from rest_framework.request import Request

    if not isinstance(request, (HttpRequest, Request, ASGIRequest)):
        return f"{__name__}.is_authenticated_request.invalid_request_{random.randint(1, 1000000)}"

    path = request.path if hasattr(request, "path") else "unknown_path"
    method = request.method if hasattr(request, "method") else "unknown_method"
    username = getattr(getattr(request, "user", None), "username", "unknown_user")
    cache_key = f"{__name__}.is_authenticated_request.{method}_{path}_{username}"
    return cache_key


def _check_is_authenticated_request(request: Optional[RequestType]) -> bool:
    """
    Return whether the user of a request is authenticated, without using the cache.

    Exceptions are logged and not raised.

    :param request: The request, or None.
    :returns: True if ``request.user.is_authenticated`` is True.
    """
    # pylint: disable=import-outside-toplevel
    from django.core.handlers.asgi import ASGIRequest
    from django.http import HttpRequest
    from rest_framework.request import Request

    try:
        if not isinstance(request, (HttpRequest, Request, ASGIRequest)):
            logger.warning(
                "Invalid request type: %s, expected HttpRequest, Request, or ASGIRequest",
                type(request),
            )
            return False

        has_user = hasattr(request, "user")
        if not has_user:
            logger.debug(
                "Request does not have 'user' attribute - returning False",
            )
            return False

        has_is_authenticated = hasattr(request.user, "is_authenticated")
        if not has_is_authenticated:
            # this should not happen in normal code, hence the warning
            logger.warning(
                "Request.user of type %s does not have 'is_authenticated' attribute - returning False",
                type(request.user),
            )
            return False

        retval = request.user.is_authenticated
        if retval:
            return True
        return _unauthenticated_request_result(request, retval)

    # pylint: disable=W0718
    except Exception as e:
        logger.error("failed: %s", logging.SmarterFormattedText.text(str(e)))
        return False


def _unauthenticated_request_result(request: RequestType, retval: bool) -> bool:
    """
    Log the properties of an unauthenticated request, and return the result for it.

    The log contains the request's ``SMARTER_IS_INTERNAL_API_REQUEST`` flag, and the first four characters of its
    ``Authorization`` header, i.e. the beginning of the scheme's name.

    :param request: The request.
    :param retval: The value of ``request.user.is_authenticated``.
    :returns: ``retval`` if the request has headers, or else False.
    """
    if hasattr(request, SMARTER_IS_INTERNAL_API_REQUEST):
        logger.debug(
            "Request has SMARTER_IS_INTERNAL_API_REQUEST=%s",
            getattr(request, SMARTER_IS_INTERNAL_API_REQUEST, False),
        )

    # check request head for Authorization
    if hasattr(request, "headers") and request.headers is not None:
        auth_header = request.headers.get("Authorization")
        if auth_header:
            logger.debug(
                "Request has Authorization header (first 4 chars): %s",
                str(auth_header)[:4],
            )
        else:
            logger.debug(
                "Request does not have Authorization header",
            )
        return retval
    return False


__all__ = ["is_authenticated_request"]
