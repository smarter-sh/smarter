"""
Smarter.common.utils.request
=============================

Helpers for request authentication detection in Django and DRF.

This module provides the ``is_authenticated_request`` function, which determines whether a given
request object is authenticated. It supports Django's ``HttpRequest``, Django REST Framework's ``Request``,
and ASGIRequest types, and provides extensive logging for debugging and auditing purposes.

**Example usage:**

.. code-block:: python

    from smarter.common.utils import is_authenticated_request
    from django.http import HttpRequest

    request = HttpRequest()
    request.user = SomeUserObject()
    authenticated = is_authenticated_request(request)
    print(authenticated)  # True or False depending on user.is_authenticated
"""

import random
from typing import TYPE_CHECKING, Optional, Union

from smarter.common.const import SMARTER_IS_INTERNAL_API_REQUEST
from smarter.lib import logging

from .uri import smarter_build_absolute_uri

if TYPE_CHECKING:
    from django.core.handlers.asgi import ASGIRequest
    from django.http import HttpRequest
    from rest_framework.request import Request

logger = logging.getSmarterLogger(__name__)
RequestType = Union["HttpRequest", "Request", "ASGIRequest"]


def is_authenticated_request(request: Optional[RequestType]) -> bool:
    """
    Determines whether the provided request is authenticated.

    Provides extensive logging for debugging purposes.

    :param request: The request object to check. This can be an instance of :class:`django.http.HttpRequest`, :class:`rest_framework.request.Request`, or :class:`django.core.handlers.wsgi.ASGIRequest`. If ``None`` is provided, the function will return ``False``.

    :type request: Optional[Union[HttpRequest, Request, ASGIRequest]]

    :return: Returns ``True`` if the request is authenticated (i.e., the request has a ``user`` attribute and ``user.is_authenticated`` is ``True``). Returns ``False`` otherwise.
    :rtype: bool

    :raises Exception: Any unexpected error during attribute access will be caught and logged; the function will return ``False`` in such cases.

    .. note::
        This function is compatible with Django and Django REST Framework request objects. It also supports ASGIRequest and can be used in unit tests with mock objects that have the required attributes.

    .. warning::
        If the request object does not have a ``user`` attribute, or if ``user.is_authenticated`` is not available, the function will return ``False``. Any exceptions are logged as warnings.

    **Example usage:**

    .. code-block:: python

        from smarter.common.utils import is_authenticated_request
        from django.http import HttpRequest

        request = HttpRequest()
        request.user = SomeUserObject()
        authenticated = is_authenticated_request(request)
        print(authenticated)  # True or False depending on user.is_authenticated

    .. code-block:: python

        # Example with DRF Request
        from rest_framework.request import Request

        drf_request = Request(...)
        authenticated = is_authenticated_request(drf_request)
        print(authenticated)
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
    Build the cache key of :func:`is_authenticated_request` for one request.

    A valid request gets a key made of its method, path and username. Anything else gets a key
    with a random number in it, so that its result is never shared with another call.

    :param request: The request object to check, or ``None``.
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
    Decide whether a request is authenticated, without caching, for :func:`is_authenticated_request`.

    :param request: The request object to check, or ``None``.
    :returns: ``True`` if ``request.user.is_authenticated`` is ``True``, otherwise ``False``.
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

        is_valid_request_object = isinstance(request, (HttpRequest, Request, ASGIRequest))
        if not is_valid_request_object:
            # suggests buggy code, hence the warning
            logger.warning(
                "Invalid request object of type %s - returning False",
                type(request),
            )
            return False

        has_user = hasattr(request, "user")
        if not has_user:
            logger.debug(
                "Request does not have 'user' attribute - returning False",
            )
            return False

        has_is_authenticated = has_user and hasattr(request.user, "is_authenticated")
        if not has_is_authenticated:
            # this should not happen in normal code, hence the warning
            logger.warning(
                "Request.user of type %s does not have 'is_authenticated' attribute - returning False",
                type(request.user),
            )
            return False

        url = smarter_build_absolute_uri(request)
        if is_valid_request_object and has_user and has_is_authenticated:
            retval = request.user.is_authenticated
            if retval:
                return True
        else:
            logger.debug(
                "Request is not authenticated - returning False URL: %s",
                url,
            )
            return False
        return _unauthenticated_request_result(request, retval)

    # pylint: disable=W0718
    except Exception as e:
        logger.error("failed: %s", logging.SmarterFormattedText.text(str(e)))
        return False


def _unauthenticated_request_result(request: RequestType, retval: bool) -> bool:
    """
    Log what a request that is not authenticated carries, and return the result for it.

    Logs the request's ``SMARTER_IS_INTERNAL_API_REQUEST`` flag, if it has one, and whether it has an
    ``Authorization`` header (only the header's first four characters).

    :param request: The request, whose ``user.is_authenticated`` is false.
    :param retval: The value of ``request.user.is_authenticated``.
    :returns: ``retval`` if the request has headers, otherwise ``False``.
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
