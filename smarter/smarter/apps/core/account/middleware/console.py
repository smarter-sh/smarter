"""
Middleware that applies the choices a signed-in user made in the web console to each request.

- :class:`SmarterUserProfileSelectionMiddleware`: the user profile, for a user who belongs to several accounts. See
  :mod:`smarter.apps.core.account.session.profile_selection`.
- :class:`SmarterLocaleMiddleware`: the language, if the browser has no language cookie. See
  :mod:`smarter.apps.core.account.session.language`.

Neither applies to a request that authenticates with an api key, because such a request has no browser session.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import cast

from django.conf import settings
from django.http import HttpRequest, HttpResponseBase
from django.middleware.locale import LocaleMiddleware
from django.utils import translation

from smarter.apps.core.account.session.language import chosen_console_language
from smarter.apps.core.account.session.profile_selection import (
    SELECTED_USER_PROFILE_SESSION_KEY,
    selected_user_profile_id,
)
from smarter.common.mixins import SmarterMiddlewareMixin
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class SmarterUserProfileSelectionMiddleware(SmarterMiddlewareMixin):
    """
    Middleware that applies the user profile which a user chose in the web console to each of their requests.

    A person can belong to several accounts, such as a student who takes two courses, and works in one at a time. They
    choose it with **Change Profile** in the user menu, which stores the profile's id in the session. For each request,
    this middleware copies the id into
    :data:`~smarter.apps.core.account.session.profile_selection.selected_user_profile_id`, and resets it afterwards.
    Without a choice, the value is None.

    It leaves two kinds of requests alone. An api key acts as its own user, so a request with an ``Authorization: Token
    ...`` header ignores what a browser session chose. Paths that need no session, such as health checks, are also
    skipped.

    The class must come after ``SessionMiddleware`` in ``settings.MIDDLEWARE``. It doesn't check that the profile
    belongs to the user, because it doesn't read ``request.user``. The functions that use the id check it.
    """

    sync_capable = True
    async_capable = True

    def __call__(self, request: HttpRequest) -> Awaitable[HttpResponseBase] | HttpResponseBase:
        """
        Process the request with the user profile that the user selected in the web console.

        The selection is read from the session. It is ignored for exempt paths and for requests with an API key, and
        reset after the response.

        :param request: The request.
        :returns: The response, or an awaitable of it on an ASGI server.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path) or self.has_api_token(request):
            return super().__call__(request)

        session = getattr(request, "session", None)
        token = selected_user_profile_id.set(
            self.as_profile_id(session.get(SELECTED_USER_PROFILE_SESSION_KEY) if session is not None else None)
        )
        try:
            return super().__call__(request)
        finally:
            selected_user_profile_id.reset(token)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Process the request on an ASGI server.

        See :meth:`__call__`.

        :param request: The request.
        :returns: The response.
        """
        async_get_response = cast(Callable[[HttpRequest], Awaitable[HttpResponseBase]], super().__acall__)

        if self.deserves_amnesty(request.path) or self.has_api_token(request):
            return await async_get_response(request)

        session = getattr(request, "session", None)
        token = selected_user_profile_id.set(
            self.as_profile_id(await session.aget(SELECTED_USER_PROFILE_SESSION_KEY) if session is not None else None)
        )
        try:
            return await async_get_response(request)
        finally:
            selected_user_profile_id.reset(token)

    @property
    def formatted_class_name(self) -> str:
        """Return the class name and the instance id, formatted for log messages."""
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @staticmethod
    def has_api_token(request: HttpRequest) -> bool:
        """
        Return whether a request authenticates with an api key.

        :param request: The request.
        :returns: True if its ``Authorization`` header starts with ``Token``.
        """
        headers = getattr(request, "headers", None)
        return bool(headers is not None and headers.get("Authorization", "").startswith("Token "))

    def as_profile_id(self, value: object) -> int | None:
        """
        Return the session's value as a user profile id.

        :param value: The value that the session holds under the session key.
        :returns: The id, or None if the value is missing or malformed. A malformed value is logged.
        """
        if value is None:
            return None
        try:
            return int(value)  # type: ignore[call-overload]
        except (TypeError, ValueError):
            logger.warning("ignored a malformed session value: %r", value)
            return None


RESTORED_LANGUAGE_ATTRIBUTE = "smarter_restored_language"
"""The request attribute in which :class:`SmarterLocaleMiddleware` stores the language that it restored."""


class SmarterLocaleMiddleware(LocaleMiddleware):
    """
    Django's ``LocaleMiddleware``, extended to restore the language that a signed-in user chose earlier.

    Django takes the language from the language cookie, or else from the browser's ``Accept-Language`` header. On
    another device, or after the cookies were cleared, a user would therefore lose the language that they chose. In that
    case this middleware reads it from the user's profile
    (:func:`~smarter.apps.core.account.session.language.chosen_console_language`), activates it, and sets the cookie on
    the response, so that the profile is read only once.

    A request with an api key is left to Django, because it has no browser to keep a cookie.

    The class must come after ``AuthenticationMiddleware``, because it reads ``request.user``, and before
    ``CommonMiddleware``.
    """

    def process_request(self, request: HttpRequest) -> None:
        """
        Activate the language of a request, restoring the user's own choice if the browser has no language cookie.

        :param request: The request, whose ``LANGUAGE_CODE`` is set.
        """
        super().process_request(request)
        if settings.LANGUAGE_COOKIE_NAME in request.COOKIES:
            return
        if SmarterUserProfileSelectionMiddleware.has_api_token(request):
            return
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return
        code = chosen_console_language(user.pk)
        if not code:
            return
        translation.activate(code)
        request.LANGUAGE_CODE = translation.get_language()  # type: ignore[attr-defined]
        setattr(request, RESTORED_LANGUAGE_ATTRIBUTE, code)
        logger.debug("restored language %s for user %s", code, user.pk)

    def process_response(self, request: HttpRequest, response: HttpResponseBase) -> HttpResponseBase:
        """
        Set the language cookie on the response, if :meth:`process_request` restored the user's language.

        The cookie has the same settings as the one that Django's ``set_language`` view sets.

        :param request: The request.
        :param response: The response.
        :returns: The response.
        """
        code = getattr(request, RESTORED_LANGUAGE_ATTRIBUTE, None)
        if code:
            # the cookie that django.views.i18n.set_language sets, with the same settings.
            response.set_cookie(
                settings.LANGUAGE_COOKIE_NAME,
                code,
                max_age=settings.LANGUAGE_COOKIE_AGE,
                path=settings.LANGUAGE_COOKIE_PATH,
                domain=settings.LANGUAGE_COOKIE_DOMAIN,
                secure=settings.LANGUAGE_COOKIE_SECURE,
                httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
                samesite=settings.LANGUAGE_COOKIE_SAMESITE,
            )
        return super().process_response(request, response)  # type: ignore[arg-type]
