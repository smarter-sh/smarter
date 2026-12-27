"""Construction of the absolute url of a request."""

from typing import Optional
from unittest.mock import Mock

from django.http import HttpRequest

from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator

logger = logging.getSmarterLogger(__name__)


def _get_host(request: "HttpRequest") -> str:
    """
    Return the host of a request.

    The host comes from ``request.get_host()``, or else from ``HTTP_HOST`` or ``SERVER_NAME`` in ``request.META``.

    :param request: The request.
    :returns: The host, or ``testserver`` if the request has none.
    """
    try:
        # Try Django's get_host method first. works well except that
        # it can raise KeyError on certain edge cases.
        if hasattr(request, "get_host"):
            retval = request.get_host()
            logger.debug(
                "obtained host from %s request.get_host(): %s",
                type(request).__name__,
                retval,
            )
            return retval
    except KeyError:
        pass
    if hasattr(request, "META") and "HTTP_HOST" in request.META:
        retval = request.META["HTTP_HOST"]
        logger.debug(
            "obtained host from %s request.META['HTTP_HOST']: %s",
            type(request).__name__,
            retval,
        )
        return retval
    if hasattr(request, "META") and "SERVER_NAME" in request.META:
        retval = request.META["SERVER_NAME"]
        logger.debug(
            "obtained host from %s request.META['SERVER_NAME']: %s",
            type(request).__name__,
            retval,
        )
        return retval
    logger.warning(
        "could not determine host from %s request; returning 'testserver'",
        type(request).__name__,
    )
    return "testserver"


def _url_from_build_absolute_uri(request: "HttpRequest") -> Optional[str]:
    """
    Return the result of Django's ``request.build_absolute_uri()``.

    Exceptions are logged and not raised.

    :param request: The request.
    :returns: The url, or None if the method isn't available, fails, or returns an empty value.
    """
    if hasattr(request, "build_absolute_uri") and getattr(request, "META", {}).get("SERVER_NAME") is not None:
        try:
            url = request.build_absolute_uri()
            if url:
                return url
        # pylint: disable=W0718
        except Exception as e:
            logger.warning(
                "failed to call request.build_absolute_uri(): %s",
                logging.SmarterFormattedText.text(str(e), logging.SmarterFormattedText.DARK_RED),
            )
    return None


def _url_from_request_attributes(request: "HttpRequest") -> Optional[str]:
    """
    Build the url of a request from its scheme, host and path.

    Exceptions are logged and not raised.

    :param request: The request.
    :returns: The url, or None if it can't be built or isn't valid.
    """
    try:
        scheme = getattr(request, "scheme", None) or getattr(request, "META", {}).get("wsgi.url_scheme", "http")
        host = _get_host(request)
        path = getattr(request, "get_full_path", lambda: None)() or "/"
        url = f"{scheme}://{host}{path}"
        if SmarterValidator.is_valid_url(url):
            logger.debug(
                "built URL from request attributes: %s",
                url,
            )
            return url
    except KeyError as e:
        logger.debug(
            "could not build url from request attributes due to a KeyError: %s",
            logging.SmarterFormattedText.text(str(e), logging.SmarterFormattedText.DARK_RED),
        )
    # pylint: disable=W0718
    except Exception as e:
        logger.debug(
            "failed to build URL from request attributes: %s (%s)",
            logging.SmarterFormattedText.text(str(e), logging.SmarterFormattedText.DARK_RED),
            type(e),
        )
    return None


def smarter_build_absolute_uri(request: "HttpRequest") -> Optional[str]:
    """
    Return the absolute url of a request.

    Unlike Django's ``request.build_absolute_uri()``, this function also accepts incomplete requests, such as those of
    unit tests, for which it builds the url from the attributes that are available.

    :param request: A Django or Django REST Framework request, a mock, or None.
    :returns: The url. It is ``http://testserver/mockpath/`` for a mock, and ``http://testserver/unknown/`` if the url
        can't be determined.
    """

    if request is None:
        retval = "http://testserver/unknown/"
        logger.warning(
            "called with None request. Returning fallback URL: %s",
            retval,
        )
        return retval

    if isinstance(request, Mock):
        retval = "http://testserver/mockpath/"
        logger.debug(
            "called with Mock request; returning fake test URL: %s",
            retval,
        )
        return retval

    # Try to use Django's build_absolute_uri if available
    url = _url_from_build_absolute_uri(request)
    if url:
        return url

    # Try to build from scheme, host, and path
    url = _url_from_request_attributes(request)
    if url:
        return url

    # do this last since we have to import
    # pylint: disable=import-outside-toplevel
    from rest_framework.request import Request

    if isinstance(request, Request):
        # recast DRF Request to Django HttpRequest
        # pylint: disable=W0212
        if hasattr(request, "_request"):
            logger.debug(
                "recasting DRF Request to Django HttpRequest",
            )
            request = request._request  # type: ignore
        if hasattr(request, "build_absolute_uri"):
            logger.debug(
                "obtaining URL from recast DRF request.build_absolute_uri()",
            )
            return request.build_absolute_uri()

    # Fallback: synthesize a generic test URL
    logger.debug(
        "could not determine URL, returning fallback test URL",
    )
    return "http://testserver/unknown/"


__all__ = ["smarter_build_absolute_uri"]
