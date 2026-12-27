"""
Middleware that helps to find a view or middleware that returns an invalid response.

Each middleware and view must return an :class:`~django.http.HttpResponseBase`. If one of them returns something else,
e.g. None or a coroutine that wasn't awaited, the error often occurs in a different middleware, and doesn't name the
cause. :class:`MiddlewareDebugMiddleware` logs the type of each response, and raises an exception for an invalid one.

It isn't enabled. To use it in development, uncomment its entry in ``MIDDLEWARE`` in :mod:`smarter.settings.base.apps`.
Its position in the list determines which responses it examines: those of all entries below it.
"""

from collections.abc import Awaitable
from functools import cached_property

from django.http import HttpRequest, HttpResponseBase

from smarter.common.mixins import SmarterMiddlewareMixin
from smarter.common.mixins.helper_mixin import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MIDDLEWARE_LOGGING])
logger.debug(
    "is %s",
    SmarterHelperMixin().formatted_state_ready,
)


class MiddlewareDebugMiddleware(SmarterMiddlewareMixin):
    """
    Log each request and the type of its response, and raise an exception if the response is invalid.

    The messages are logged at DEBUG level, if the ``MIDDLEWARE_LOGGING`` waffle switch is active.
    """

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Process a request in sync mode, or delegate to :meth:`__acall__` in async mode.

        Requests for paths that are exempt from middleware, such as health checks, aren't logged.

        :param request: The HTTP request.
        :returns: The response, or a coroutine in async mode.
        :raises TypeError: If the next middleware or the view didn't return a response.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return self.get_response(request)

        logger.debug("Request received: %s %s", request.method, request.path)

        response = super().__call__(request)
        logger.debug("type(response)=%s, response=%s", type(response), response)
        if not isinstance(response, HttpResponseBase):
            raise TypeError(
                f"Middleware chain expects HttpResponseBase, but returned an invalid response of {type(response)}"
            )

        return response

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Process a request in async mode.

        :param request: The HTTP request.
        :returns: The response.
        :raises TypeError: If the next middleware or the view didn't return a response.
        """
        logger.debug("Request received: %s %s", request.method, request.path)
        response = await super().__acall__(request)
        logger.debug("type(response)=%s, response=%s", type(response), response)

        if not isinstance(response, HttpResponseBase):
            raise TypeError(
                f"Middleware chain expects HttpResponseBase, but returned an invalid response of {type(response)}"
            )

        return response

    @cached_property
    def formatted_class_name(self) -> str:
        """
        The formatted name of the class for log messages.

        It includes the id of the instance, e.g.
        ``smarter.lib.django.middleware.debug.MiddlewareDebugMiddleware[12345678]``.

        :returns: The formatted name.
        """
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)
