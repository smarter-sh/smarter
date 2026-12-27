"""
Django middleware that associates log records with the request during which they are logged.

:class:`SmarterRequestLogContextMiddleware` stores the identity of the request in context variables, which
:class:`~smarter.lib.logging.redis_log_handler.RedisLogHandler` reads when it publishes a log record. The web console
uses them to stream the server logs of one user, one request or one chat.

Add the middleware to Django's ``MIDDLEWARE`` setting:

.. code-block:: python

    MIDDLEWARE = [
        # ...
        "smarter.lib.logging.middleware.SmarterRequestLogContextMiddleware",
        # ...
    ]

It is active while the Waffle switch ``SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_SERVER_LOGS`` is on.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextvars import Token
from typing import cast

from django.http import HttpRequest, HttpResponseBase

from smarter.common.mixins import SmarterMiddlewareMixin
from smarter.common.mixins.helper_mixin import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.django import waffle

from .redis_log_handler import (
    get_user_context,
    job_id_factory,
    request_id_context,
    session_key_context,
    user_id_context,
    valid_request_id,
    valid_session_key,
)

REQUEST_ID_HEADER = "X-Smarter-RequestId"
"""The header with which the web console identifies a request, so that it can find the log records of that request."""

logger = logging.getSmarterLogger(__name__)

if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_SERVER_LOGS):
    logger.debug("SmarterRequestLogContextMiddleware is %s", SmarterHelperMixin().formatted_state_ready)
else:
    logger.debug(
        "SmarterRequestLogContextMiddleware is %s. Enable with Django waffle in the admin console.",
        SmarterHelperMixin().formatted_state_not_ready,
    )


class SmarterRequestLogContextMiddleware(SmarterMiddlewareMixin):
    """
    Set the logging context variables for the duration of a request.

    The following context variables of :mod:`smarter.lib.logging.redis_log_handler` are set:

    - ``user_id_context``: ``<ModelClass>.<username>`` for an authenticated user, or a new job id for an anonymous one.
    - ``request_id_context``: the ``X-Smarter-RequestId`` header, if it is a valid request id. The web console sends it
      to stream the logs of a single request, e.g. in the Server Logs tab of the Prompt Passthrough.
    - ``session_key_context``: the ``session_key`` query parameter, if it is a valid chat session key. The Console of
      the workbench uses it to stream the logs of a single chat.

    The middleware supports both synchronous and asynchronous request handling.
    """

    sync_capable = True
    async_capable = True

    def __call__(self, request: HttpRequest) -> Awaitable[HttpResponseBase] | HttpResponseBase:
        """
        Handle a request within its logging context.

        The context is not set if the ``ENABLE_WEB_CONSOLE_SERVER_LOGS`` switch is off, or if the path is exempt from
        middleware processing.

        :param request: The request.
        :returns: The response, or in asynchronous mode, an awaitable of the response.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return super().__call__(request)

        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_SERVER_LOGS):
            return super().__call__(request)

        context = self.get_sync_context(request)
        logger.debug("called. Setting context=%s", context)
        token = self.set_logging_context(context)
        request_token = request_id_context.set(self.get_request_id(request))
        session_token = session_key_context.set(self.get_session_key(request))
        # purge_log_context(context)

        try:
            return self.get_response(request)
        finally:
            session_key_context.reset(session_token)
            request_id_context.reset(request_token)
            self.reset_logging_context(token)
            logger.debug("reset logging context=%s", context)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Handle an asynchronous request within its logging context.

        The context is not set if the ``ENABLE_WEB_CONSOLE_SERVER_LOGS`` switch is off.

        :param request: The request.
        :returns: The response.
        """
        async_get_response = cast(Callable[[HttpRequest], Awaitable[HttpResponseBase]], super().__acall__)

        if not await waffle.async_switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_SERVER_LOGS):
            return await async_get_response(request)

        context = await self.get_async_context(request)

        logger.debug("setting async logging context=%s", context)
        token = self.set_logging_context(context)
        request_token = request_id_context.set(self.get_request_id(request))
        session_token = session_key_context.set(self.get_session_key(request))

        try:
            return await async_get_response(request)
        finally:
            session_key_context.reset(session_token)
            request_id_context.reset(request_token)
            self.reset_logging_context(token)
            logger.debug("reset async logging context=%s", context)

    @property
    def formatted_class_name(self) -> str:
        """The middleware instance's dotted class name, formatted for log messages."""
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @staticmethod
    def set_logging_context(context: str) -> Token:
        """
        Set the user context of the current request.

        :param context: The user context, e.g. ``User.ada``, or a job id.
        :returns: The token with which :meth:`reset_logging_context` restores the previous value.
        """
        token = user_id_context.set(context)
        return token

    @staticmethod
    def reset_logging_context(token: Token) -> None:
        """
        Restore the previous user context.

        :param token: The token returned by :meth:`set_logging_context`.
        """
        user_id_context.reset(token)

    @staticmethod
    def get_request_id(request: HttpRequest) -> str | None:
        """
        Return the value of the request's ``X-Smarter-RequestId`` header.

        :param request: The request.
        :returns: The request id, or None if the header is missing or invalid.
        """
        headers = getattr(request, "headers", None)
        request_id = None
        if headers is not None:
            request_id = headers.get(REQUEST_ID_HEADER)
        return valid_request_id(request_id)

    @staticmethod
    def get_session_key(request: HttpRequest) -> str | None:
        """
        Return the value of the request's ``session_key`` query parameter.

        :param request: The request.
        :returns: The chat session key, or None if the parameter is missing or invalid.
        """
        query = getattr(request, "GET", None)
        session_key = None
        if query is not None:
            session_key = query.get("session_key")
        return valid_session_key(session_key)

    def get_sync_context(self, request: HttpRequest) -> str:
        """
        Return the user context of a synchronous request.

        :param request: The request.
        :returns: The user context of an authenticated user, e.g. ``User.ada``, otherwise a new job id.
        """

        user = getattr(request, "user", None)

        if self.is_authenticated(user):
            return get_user_context(user)

        return job_id_factory()

    async def get_async_context(self, request: HttpRequest) -> str:
        """
        Return the user context of an asynchronous request.

        :param request: The request.
        :returns: The user context of an authenticated user, e.g. ``User.ada``, otherwise a new job id.
        """

        auser = getattr(request, "auser", None)

        if auser is None:
            return job_id_factory()

        user = await auser()

        if self.is_authenticated(user):
            return get_user_context(user)

        return job_id_factory()

    @staticmethod
    def is_authenticated(user: object) -> bool:
        """
        Return whether a user is authenticated.

        :param user: The user of the request, which may be None or lack an ``is_authenticated`` attribute.
        :returns: True if the user is authenticated.
        """
        if user is None:
            return False
        authenticated = getattr(user, "is_authenticated", False)
        return bool(authenticated)
