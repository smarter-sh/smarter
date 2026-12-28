"""
Rate limits for Smarter's APIs.

All APIs are rate limited, since a request can incur LLM charges. Authenticated requests are limited per user, and
anonymous requests per IP address. The rates are configured with ``smarter_settings.app_api_throttle_rate_user`` and
``smarter_settings.app_api_throttle_rate_anon``, e.g. ``600/minute``. The value ``none`` disables a limit.

- **Django REST Framework views** use ``REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"]``.
- **The APIs of deployed LLMClients** are plain Django views, derived from
  :class:`smarter.apps.core.account.views.base.SmarterOptionallyAuthenticatedApiView`, whose ``dispatch()`` method calls
  :func:`throttle_wait`.

If a client exceeds a limit, the response is ``429 Too Many Requests`` with a ``Retry-After`` header. The counters are
stored in the Redis cache (:data:`cache_results.lazy.lazy_cache`), and are shared by all pods. While Redis is
unavailable, the limits aren't enforced (:class:`SmarterCacheFailOpenThrottleMixin`).
"""

from typing import Optional

from cache_results import lazy_cache
from django.http import HttpRequest
from rest_framework.throttling import (
    AnonRateThrottle,
    SimpleRateThrottle,
    UserRateThrottle,
)

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.cache.exceptions import CACHE_EXCEPTIONS

logger = logging.getSmarterLogger(__name__)


class SmarterCacheFailOpenThrottleMixin:
    """
    Allow requests while the cache that stores the counters is unavailable.

    ``SimpleRateThrottle.allow_request()`` in Django REST Framework doesn't handle cache errors, so all throttled views
    would respond with ``500`` during a Redis outage. With this mixin, the rate limits, including that of
    :class:`SmarterCredentialsRateThrottle`, are suspended instead, and a warning is logged for each request that isn't
    checked.
    """

    def allow_request(self, request, view) -> bool:
        """
        Return whether a request is permitted.

        :param request: The request.
        :param view: The view that handles the request.
        :returns: True if the request is within the limit, or if the cache is unavailable.
        """
        try:
            allowed = super().allow_request(request, view)  # type: ignore[misc]
        except CACHE_EXCEPTIONS as e:
            # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
            logger.warning(
                "the cache failed, letting %s %s through %s unthrottled: %s",
                request.method,
                request.path,
                type(self).__name__,
                e,
            )
            return True
        return allowed


class SmarterAnonRateThrottle(SmarterCacheFailOpenThrottleMixin, AnonRateThrottle):
    """
    Limit the number of requests that an IP address can send to the api without authentication.

    The rate is ``smarter_settings.app_api_throttle_rate_anon``. Authenticated requests are limited by
    :class:`SmarterUserRateThrottle` instead. If the cache is unavailable, all requests are permitted, see
    :class:`SmarterCacheFailOpenThrottleMixin`.
    """

    cache = lazy_cache  # type: ignore[assignment]

    def get_rate(self) -> Optional[str]:
        """
        Return the rate from ``smarter_settings``, instead of from Django REST Framework's settings.

        :returns: The rate, e.g. ``120/minute``, or None if the limit is disabled.
        """
        return smarter_settings.app_api_throttle_rate_anon


class SmarterUserRateThrottle(SmarterCacheFailOpenThrottleMixin, UserRateThrottle):
    """
    Limit the request rate of authenticated users.

    The rate is ``smarter_settings.app_api_throttle_rate_user``. It also applies to anonymous requests, per IP address,
    in addition to the limit of :class:`SmarterAnonRateThrottle`.
    """

    cache = lazy_cache  # type: ignore[assignment]

    def get_rate(self) -> Optional[str]:
        """
        Return the rate from ``smarter_settings``, instead of from Django REST Framework's settings.

        :returns: The rate, e.g. ``600/minute``, or None if the limit is disabled.
        """
        return smarter_settings.app_api_throttle_rate_user


CREDENTIALS_THROTTLE_RATE = "10/minute"
"""
The maximum rate of login, registration and password reset requests per IP address.

It is considerably lower than the general rates, since each request tests a password or sends an email.
"""


class SmarterCredentialsRateThrottle(SmarterCacheFailOpenThrottleMixin, SimpleRateThrottle):
    """
    Limit the rate of requests that verify a password or send an email, per IP address.

    The console's account API applies it to login, registration and password reset requests, in addition to the general
    limits. All of these requests share a single counter, so that the limit can't be circumvented by alternating between
    them. The rate is :data:`CREDENTIALS_THROTTLE_RATE`.
    """

    cache = lazy_cache  # type: ignore[assignment]
    scope = "credentials"

    def get_rate(self) -> Optional[str]:
        """
        Return the rate.

        :returns: :data:`CREDENTIALS_THROTTLE_RATE`.
        """
        return CREDENTIALS_THROTTLE_RATE

    def get_cache_key(self, request, view) -> str:
        """
        Return the cache key of the counter for the IP address of a request.

        :param request: The request.
        :param view: The view that handles the request.
        :returns: The cache key.
        """
        ident = self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


def credentials_throttle_wait(request: HttpRequest, view) -> Optional[int]:
    """
    Check a request against :class:`SmarterCredentialsRateThrottle`.

    :param request: The request.
    :param view: The view that handles the request.
    :returns: None if the request is permitted, otherwise the number of seconds until it can be repeated.
    """
    throttle = SmarterCredentialsRateThrottle()
    if throttle.allow_request(request, view):  # type: ignore[arg-type]
        return None
    wait = throttle.wait()
    if wait is None:
        wait = 1
    logger.warning(
        "throttled %s %s for %s seconds",
        request.method,
        request.path,
        wait,
    )
    return max(1, int(wait))


SMARTER_THROTTLE_CLASSES = [SmarterAnonRateThrottle, SmarterUserRateThrottle]
"""The throttles of every Smarter api, in the order in which they are checked."""


def throttle_wait(request: HttpRequest, view) -> Optional[int]:
    """
    Check the request of a plain Django view against :data:`SMARTER_THROTTLE_CLASSES`.

    Django REST Framework views are checked through their ``throttle_classes`` attribute. This function applies the same
    limits, with the same counters, to all other views.

    :param request: The request. Its ``user`` attribute determines whether it is limited per user or per IP address.
    :param view: The view that handles the request.
    :returns: None if the request is permitted, otherwise the number of seconds until it can be repeated.
    """
    waits = []
    for throttle_class in SMARTER_THROTTLE_CLASSES:
        throttle = throttle_class()
        if not throttle.allow_request(request, view):  # type: ignore[arg-type]
            waits.append(throttle.wait())
    if not waits:
        return None
    # a throttle's wait() is None when it can't say how long to wait.
    known_waits = []
    for throttle_wait_seconds in waits:
        if throttle_wait_seconds is not None:
            known_waits.append(throttle_wait_seconds)
    wait = max(known_waits, default=1)
    logger.warning(
        "throttled %s %s for %s seconds",
        request.method,
        request.path,
        wait,
    )
    return max(1, int(wait))


__all__ = [
    "CREDENTIALS_THROTTLE_RATE",
    "SMARTER_THROTTLE_CLASSES",
    "SmarterAnonRateThrottle",
    "SmarterCacheFailOpenThrottleMixin",
    "SmarterCredentialsRateThrottle",
    "SmarterUserRateThrottle",
    "credentials_throttle_wait",
    "throttle_wait",
]
