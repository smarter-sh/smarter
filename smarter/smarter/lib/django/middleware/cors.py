"""
CORS middleware, based on ``django-cors-headers``, that can be disabled with a waffle switch.

:class:`SmarterCorsMiddleware` extends :class:`corsheaders.middleware.CorsMiddleware`, which determines the permitted
origins from the ``CORS_*`` Django settings, e.g. ``CORS_ALLOWED_ORIGINS`` and ``CORS_ALLOWED_ORIGIN_REGEXES``. The
settings of the local environment add the localhost origins.

The CORS headers aren't added in the following cases:

- The path is exempt from middleware, e.g. a health check
  (:meth:`smarter.common.mixins.SmarterHelperMixin.deserves_amnesty`).
- The ``ENABLE_MIDDLEWARE_CORS`` switch is inactive.

The middleware supports both sync and async mode. All requests share one instance, so it doesn't store any request
state.
"""

from __future__ import annotations

from collections.abc import Awaitable
from functools import cached_property
from inspect import isawaitable, iscoroutinefunction

from asgiref.sync import markcoroutinefunction
from corsheaders.middleware import CorsMiddleware
from django.http import HttpRequest, HttpResponseBase

from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.django import waffle

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.MIDDLEWARE_LOGGING])
if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_CORS):
    logger.debug(
        "is %s",
        SmarterHelperMixin().formatted_state_ready,
    )
else:
    logger.debug(
        "is %s. Enable with Django waffle in the admin console.",
        SmarterHelperMixin().formatted_state_not_ready,
    )


class SmarterCorsMiddleware(CorsMiddleware, SmarterHelperMixin):
    """
    Add CORS headers to responses if the ``ENABLE_MIDDLEWARE_CORS`` switch is active.

    **Example**

    Add it to the ``MIDDLEWARE`` setting::

        MIDDLEWARE = [
            ...
            'smarter.lib.django.middleware.cors.SmarterCorsMiddleware',
            ...
        ]
    """

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        """
        Initialize the middleware, and determine whether it runs in async mode.

        :param get_response: The next middleware or the view.
        """
        super().__init__(get_response)

        self.get_response = get_response
        self.async_mode = iscoroutinefunction(get_response)

        if self.async_mode:
            markcoroutinefunction(self)

    @cached_property
    def formatted_class_name(self) -> str:
        """The formatted name of the class for log messages, including the id of the instance."""
        class_name = f"{__name__}.{SmarterCorsMiddleware.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Process a request in sync mode, or delegate to :meth:`__acall__` in async mode.

        :param request: The HTTP request.
        :returns: The response, or a coroutine in async mode. CORS headers aren't added if the path is exempt or the
            switch is inactive.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return self.get_response(request)

        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_CORS):
            return self.get_response(request)

        return super().__call__(request)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Process a request in async mode.

        :param request: The HTTP request.
        :returns: The response. CORS headers aren't added if the path is exempt or the switch is inactive.
        """
        skipped = self.deserves_amnesty(request.path)
        if not skipped:
            enabled = await waffle.async_switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_CORS)
            skipped = not enabled
        if skipped:
            result = self.get_response(request)
            if isawaitable(result):
                return await result
            return result

        return await super().__acall__(request)
