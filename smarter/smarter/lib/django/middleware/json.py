"""
Middleware that converts error responses to JSON for clients that request JSON.

:class:`SmarterJsonErrorMiddleware` replaces a response if all of the following conditions are met:

- The status code is ``400`` or higher.
- The ``Accept`` header of the request contains ``application/json`` or ``application/problem+json``. Wildcards such as
  ``*/*`` aren't sufficient.
- The content type of the response isn't already JSON.

The new response has the same status code, and contains its reason phrase:

.. code-block:: json

   {
     "error": {
       "status_code": 404,
       "message": "Not Found"
     }
   }

The middleware is enabled by the ``ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR`` waffle switch, and supports both sync and
async mode.
"""

from __future__ import annotations

from collections.abc import Awaitable
from functools import cached_property
from http import HTTPStatus

from django.http import JsonResponse
from django.http.request import HttpRequest
from django.http.response import HttpResponseBase

from smarter.common.mixins import SmarterHelperMixin, SmarterMiddlewareMixin
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.MIDDLEWARE_LOGGING])

if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR):
    logger.debug(
        "is %s",
        SmarterHelperMixin().formatted_state_ready,
    )
else:
    logger.debug(
        "is %s. Enable with Django waffle in the admin console.",
        SmarterHelperMixin().formatted_state_not_ready,
    )


class SmarterJsonErrorMiddleware(SmarterMiddlewareMixin):
    """
    Replace HTML error pages with a JSON object for clients that request JSON.

    Django renders its error pages as HTML, which a program can't interpret. This middleware ensures that a client of
    the api receives JSON even for errors that occur outside of a view, e.g. an unknown URL. The status code isn't
    changed. See :mod:`smarter.lib.django.middleware.json` for the conditions and the format.
    """

    JSON_CONTENT_TYPES = (
        "application/json",
        "application/problem+json",
    )
    """
    The content types that identify JSON.

    A client requests JSON if its ``Accept`` header contains one of them, and a response with one of them isn't
    converted.
    """

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Process a request in sync mode, or delegate to :meth:`__acall__` in async mode.

        :param request: The HTTP request.
        :returns: The response, or a coroutine in async mode. It isn't converted if the path is exempt from middleware,
            e.g. a health check, or if the switch is inactive.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return super().__call__(request)

        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR):
            return super().__call__(request)

        response = super().__call__(request)
        # the switch was checked above, so skip process_response(), which would check it again.
        return self.normalize_json_error_response(request=request, response=response)  # type: ignore

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Process a request in async mode.

        :param request: The HTTP request.
        :returns: The response. It isn't converted if the switch is inactive.
        """
        if not await waffle.async_switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR):
            return await super().__acall__(request)

        response = await super().__acall__(request)
        # the switch was checked above, so skip async_process_response(), which would check it again.
        return self.normalize_json_error_response(request=request, response=response)

    @cached_property
    def formatted_class_name(self) -> str:
        """The formatted name of the class for log messages, including the id of the instance."""
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def process_response(self, request: HttpRequest, response: HttpResponseBase) -> HttpResponseBase:
        """
        Convert an error response to JSON if the ``ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR`` switch is active.

        :param request: The HTTP request.
        :param response: The response.
        :returns: The original or the converted response.
        """
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR):
            return response

        return self.normalize_json_error_response(request=request, response=response)

    async def async_process_response(self, request: HttpRequest, response: HttpResponseBase) -> HttpResponseBase:
        """
        Asynchronous version of :meth:`process_response`.

        :param request: The HTTP request.
        :param response: The response.
        :returns: The original or the converted response.
        """
        if not await waffle.async_switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR):
            return response

        # normalize_json_error_response() only reads headers and builds a dict: no I/O, so it
        # doesn't need a worker thread.
        return self.normalize_json_error_response(request=request, response=response)

    def normalize_json_error_response(self, request: HttpRequest, response: HttpResponseBase) -> HttpResponseBase:
        """
        Convert a response to JSON if it is an error, the client accepts JSON, and it isn't already JSON.

        :param request: The HTTP request.
        :param response: The response.
        :returns: The original response, or a :class:`~django.http.JsonResponse` with the same status code.
        """

        # the status code is the cheapest check, and most responses aren't errors.
        if response.status_code < HTTPStatus.BAD_REQUEST:
            return response

        if not self.client_accepts_json(request):
            return response

        if self.response_is_json(response):
            return response

        payload = self.build_error_payload(response)

        return JsonResponse(payload, status=response.status_code)

    def client_accepts_json(self, request: HttpRequest) -> bool:
        """
        Return whether the client accepts JSON.

        :param request: The HTTP request.
        :returns: True if the ``Accept`` header contains one of :attr:`JSON_CONTENT_TYPES`.
        """

        accept_header = request.headers.get("Accept", "").lower()

        if not accept_header:
            return False

        return any(content_type in accept_header for content_type in self.JSON_CONTENT_TYPES)

    @staticmethod
    def response_is_json(response: HttpResponseBase) -> bool:
        """
        Return whether the content type of a response is JSON.

        :param response: The response.
        :returns: True if the ``Content-Type`` header contains ``json``.
        """

        content_type = response.get(
            "Content-Type",
            "",
        ).lower()
        return "json" in content_type

    @staticmethod
    def build_error_payload(response: HttpResponseBase) -> SmarterDictType:
        """
        Build the content of the JSON response for an error.

        :param response: The original response.
        :returns: A dictionary with the status code and the reason phrase of the response.
        """
        payload: SmarterDictType = {
            "error": {
                "status_code": response.status_code,
                "message": response.reason_phrase,
            }
        }
        return payload
