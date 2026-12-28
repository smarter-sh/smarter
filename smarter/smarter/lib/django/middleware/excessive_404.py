"""
Middleware that temporarily blocks anonymous clients that cause an excessive number of 404 responses.

Vulnerability scanners and misconfigured crawlers typically request many URLs that don't exist.
:class:`SmarterBlockExcessive404Middleware` counts the ``404`` responses for each client IP address. When the counter
reaches :attr:`~SmarterBlockExcessive404Middleware.THROTTLE_LIMIT`, further ``404`` responses to that client are
replaced with ``403 Forbidden``. Each counted request extends the expiration of the counter by
:attr:`~SmarterBlockExcessive404Middleware.THROTTLE_TIMEOUT` seconds.

Authenticated requests, health checks and lookups of JSON Schemas aren't counted. Several users can share one public IP
address, and are then counted together.

**Unknown hosts.** Requests for hosts that Smarter doesn't serve are rejected by
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` before they reach this
middleware. That middleware calls :meth:`~SmarterBlockExcessive404Middleware.throttle_rejected_request`, which uses a
separate counter, so that these requests don't affect other users with the same IP address.

**Cache keys.** The counters are stored in the cache with the following keys:

.. code-block:: text

   excessive_404_throttle:<client_ip>
   rejected_host_throttle:<client_ip>

**Logging.** Log messages contain the path of the request and the value of the counter, but not the IP address, which is
personal data. Only every tenth counted request is logged (:attr:`~SmarterBlockExcessive404Middleware.LOG_SAMPLE_RATE`).

The middleware is enabled by the ``ENABLE_MIDDLEWARE_EXCESSIVE_404`` waffle switch, and supports both sync and async
mode.
"""

from __future__ import annotations

from collections.abc import Awaitable
from functools import cached_property
from http import HTTPStatus

from cache_results import lazy_cache as cache
from django.http import HttpRequest, HttpResponseBase, HttpResponseForbidden

from smarter.common.conf import smarter_settings
from smarter.common.mixins import SmarterHelperMixin, SmarterMiddlewareMixin
from smarter.common.utils import is_authenticated_request
from smarter.lib import logging
from smarter.lib.cache.exceptions import CACHE_EXCEPTIONS
from smarter.lib.django import waffle

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.MIDDLEWARE_LOGGING])

if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_EXCESSIVE_404):
    logger.debug(
        "is %s",
        SmarterHelperMixin().formatted_state_ready,
    )
else:
    logger.debug(
        "is %s. Enable with Django waffle in the admin console.",
        SmarterHelperMixin().formatted_state_not_ready,
    )


class SmarterBlockExcessive404Middleware(SmarterMiddlewareMixin):
    """
    Block anonymous clients for a limited time if they request many URLs that don't exist.

    A client that reaches :attr:`THROTTLE_LIMIT` receives ``403 Forbidden`` instead of ``404 Not Found``, until it
    hasn't caused another one for :attr:`THROTTLE_TIMEOUT` seconds. Valid requests of the client are still processed,
    because several users can share one IP address. See :mod:`smarter.lib.django.middleware.excessive_404` for the
    requests that aren't counted.
    """

    THROTTLE_LIMIT = 25
    """The number of ``404`` responses after which a client is blocked."""

    THROTTLE_TIMEOUT = 600
    """The time, in seconds, after the most recent counted request until the counter of a client expires."""

    LOG_SAMPLE_RATE = 10
    """The number of counted requests per log message, which prevents a scanner from filling the log."""

    # JSON schema lookups, which editors (e.g. smarter-vscode-yaml) send in
    # bursts for every manifest kind they encounter, including obsolete ones.
    IGNORED_PATH_PREFIXES = (
        "/api/v1/cli/schema/",
        "/api/v1/cli/json-schema/",
    )
    """
    The beginnings of the paths whose ``404`` responses aren't counted, i.e. those of the JSON Schemas.

    Editors such as VS Code request the schema of every kind of manifest that they encounter, including obsolete ones,
    so an ordinary user can cause many ``404`` responses at once.
    """

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Process a request in sync mode, or delegate to :meth:`__acall__` in async mode.

        :param request: The HTTP request.
        :returns: The response, ``403`` if the client is blocked, or a coroutine in async mode.
        """
        if self.async_mode:
            return self.__acall__(request)

        response = super().__call__(request)

        # process_response() returns a 403 for a client that has exceeded the limit.
        return self.process_response(request, response)  # type: ignore

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Process a request in async mode.

        :param request: The HTTP request.
        :returns: The response, or ``403`` if the client is blocked. Requests aren't counted if the switch is inactive.
        """
        if not await waffle.async_switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_EXCESSIVE_404):
            return await super().__acall__(request)

        response = await super().__acall__(request)
        return await self.async_process_response(request, response)

    @cached_property
    def formatted_class_name(self) -> str:
        """The formatted name of the class for log messages, including the id of the instance."""
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    async def async_process_response(self, request: HttpRequest, response: HttpResponseBase) -> HttpResponseBase:
        """
        Count a 404 response in async mode.

        The caller must verify that the ``ENABLE_MIDDLEWARE_EXCESSIVE_404`` switch is active.

        :param request: The HTTP request.
        :param response: The response.
        :returns: The response, or ``403`` if the client is blocked.
        """

        return self._process_response(request, response)

    def process_response(self, request: HttpRequest, response: HttpResponseBase) -> HttpResponseBase:
        """
        Count a 404 response in sync mode, if the ``ENABLE_MIDDLEWARE_EXCESSIVE_404`` switch is active.

        :param request: The HTTP request.
        :param response: The response.
        :returns: The response, or ``403`` if the client is blocked.
        """

        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_EXCESSIVE_404):
            return response

        return self._process_response(request, response)

    def _process_response(self, request: HttpRequest, response: HttpResponseBase) -> HttpResponseBase:
        """
        Count a 404 response, or replace it if the client has reached the limit.

        Other responses, exempt paths, authenticated requests and requests without a client IP address are ignored.

        :param request: The HTTP request.
        :param response: The response.
        :returns: The response, or ``403`` if the client is blocked.
        """

        if response.status_code != HTTPStatus.NOT_FOUND:
            return response

        if self.is_ignored_path(request.path):
            return response

        # Authenticated users are exempt
        if is_authenticated_request(request):
            return response

        client_ip = self.get_client_ip(request)

        if not client_ip:
            return response

        blocked = self.count_or_block(request, self.get_throttle_key(client_ip))
        if blocked is not None:
            return blocked
        return response

    def throttle_rejected_request(self, request: HttpRequest) -> HttpResponseForbidden | None:
        """
        Count a request for a host that Smarter doesn't serve.

        :class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware`, which precedes this
        middleware, rejects such requests with ``400``, and calls this method. All of them are counted, regardless of
        the path, since they are rarely sent by legitimate clients. The counter is separate from that of the 404
        responses. Reaching its limit blocks only requests for unknown hosts, and not those of other users with the same
        IP address.

        :param request: The rejected request.
        :returns: A ``403`` response if the client is blocked, otherwise None.
        """
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_EXCESSIVE_404):
            return None

        if self.deserves_amnesty(request.path):
            return None

        client_ip = self.get_client_ip(request)

        if not client_ip:
            return None

        return self.count_or_block(request, self.get_rejected_host_key(client_ip))

    def count_or_block(self, request: HttpRequest, throttle_key: str) -> HttpResponseForbidden | None:
        """
        Increment a counter, or return an error response if it has reached ``THROTTLE_LIMIT``.

        If the cache is unavailable, a warning is logged, and the request is neither counted nor blocked.

        :param request: The HTTP request.
        :param throttle_key: The cache key of the counter.
        :returns: A ``403`` response if the limit has been reached, otherwise None.
        """
        try:
            blocked_count = cache.get(throttle_key, 0)
        except CACHE_EXCEPTIONS as e:
            # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
            # The request isn't counted, and no client is blocked, until Redis is back (issue #1091).
            logger.warning("the cache failed, not counting the 404 of %s: %s", request.path, e)
            return None

        self.log_404_event(
            request=request,
            blocked_count=blocked_count,
        )

        if blocked_count >= self.THROTTLE_LIMIT:

            # the client's IP address is personal data: log the path, never the address.
            logger.warning(
                "blocked a client after %d invalid requests: %s",
                blocked_count,
                request.path,
            )

            return HttpResponseForbidden(
                "Too many invalid requests detected from your IP address. "
                f"Contact {smarter_settings.platform_branding_support_email} for assistance."
            )

        self.increment_throttle(throttle_key)

        return None

    def is_ignored_path(self, path: str) -> bool:
        """
        Return whether 404 responses for a path aren't counted.

        :param path: The path of the request.
        :returns: True for paths that are exempt from middleware, and for lookups of JSON Schemas.
        """
        return self.deserves_amnesty(path) or path.startswith(self.IGNORED_PATH_PREFIXES)

    @classmethod
    def get_throttle_key(cls, client_ip: str) -> str:
        """
        Return the cache key of the counter of 404 responses for a client.

        :param client_ip: The IP address of the client.
        :returns: The cache key.
        """
        return f"excessive_404_throttle:{client_ip}"

    @classmethod
    def get_rejected_host_key(cls, client_ip: str) -> str:
        """
        Return the cache key of the counter of requests for unknown hosts from a client.

        :param client_ip: The IP address of the client.
        :returns: The cache key.
        """
        return f"rejected_host_throttle:{client_ip}"

    def increment_throttle(self, throttle_key: str) -> None:
        """
        Increment a counter, and reset its expiration to ``THROTTLE_TIMEOUT``.

        If the cache is unavailable, a warning is logged.

        :param throttle_key: The cache key of the counter.
        """

        try:
            try:
                blocked_count = cache.incr(throttle_key)

            except ValueError:
                cache.set(
                    throttle_key,
                    1,
                    timeout=self.THROTTLE_TIMEOUT,
                )

            else:
                cache.set(
                    throttle_key,
                    blocked_count,
                    timeout=self.THROTTLE_TIMEOUT,
                )
        except CACHE_EXCEPTIONS as e:
            # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
            logger.warning("the cache failed, not counting the 404: %s", e)

    def log_404_event(
        self,
        request: HttpRequest,
        blocked_count: int,
    ) -> None:
        """
        Log a counted request at DEBUG level, once per ``LOG_SAMPLE_RATE`` requests.

        :param request: The HTTP request.
        :param blocked_count: The value of the counter before this request.
        """

        if blocked_count % self.LOG_SAMPLE_RATE != 0:
            return

        logger.debug(
            "404 probe detected count=%d path=%s",
            blocked_count,
            request.path,
        )
