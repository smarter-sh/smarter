"""
Token authentication middleware: how Smarter finds out which program sent an API request.

A person signs in to the web console once, and a session cookie identifies them from then on. A program, such as the
``smarter`` command line or a company's website, has no session. It sends its API key with every request, in a header:

.. code-block:: text

    Authorization: Token <the API key's token>

The middleware reads the header before Django calls a view. If the key is valid, the request belongs to the key's owner,
and the view needs no knowledge of API keys. If it isn't, the client receives an error at once, and the view never runs.

**How it works**

For example, a user runs ``smarter get llmclients``, and :meth:`SmarterTokenAuthenticationMiddleware.process_request`
handles the request:

1. It reads the token from the header. Most requests, such as those for the console's pages, have none, and continue to
   the next middleware without further work. So does a request whose URL isn't an API's.
2. It authenticates the token with
   :class:`~smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication`, which finds the key whose
   digest matches, and checks that it is active, hasn't expired, and may be used from the client's address.
3. It logs a warning if the key is older than :data:`~smarter.apps.core.drf.const.SMARTER_API_KEY_MAX_LIFETIME_DAYS`.
4. It makes the key's owner the user of the request, and passes the request on.

**What happens to a key that isn't accepted**

- An invalid, inactive or expired key: the response is ``401``.
- A valid key that is used from outside its allowed networks: the response is ``403``.
- A key that may call only one resource: the request continues without a user. The middleware doesn't know which
  resource the request is for, so the view decides. For example, a Proxy accepts a key that is scoped to it.

The error responses are recorded in the Smarter Journal.

**Rules**

- The middleware does nothing while the ``ENABLE_MIDDLEWARE_SMARTER_TOKEN_AUTH`` waffle switch is off. The switch is on
  by default.
- It sends the ``smarter_token_authentication_request``, ``smarter_token_authentication_success`` and
  ``smarter_token_authentication_failure`` signals of :mod:`smarter.apps.core.platform.api.signals`. They and the log
  contain only the masked token.
- It works in both synchronous and asynchronous deployments. In the latter, the authentication runs in a thread, because
  it queries the database.
"""

from __future__ import annotations

import inspect
import traceback
from collections.abc import Awaitable
from datetime import timedelta
from http import HTTPStatus

from asgiref.sync import sync_to_async
from django.http import HttpRequest, HttpResponseBase
from django.utils import timezone
from knox.settings import knox_settings
from rest_framework.authentication import get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from smarter.apps.core.account.models import User
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonErrorResponse
from smarter.apps.core.platform.api.signals import (
    smarter_token_authentication_failure,
    smarter_token_authentication_request,
    smarter_token_authentication_success,
)
from smarter.apps.core.platform.api.token_authentication import (
    SmarterAddressRefused,
    SmarterAnonymousUser,
    SmarterScopedKeyRefused,
    SmarterTokenAuthentication,
    SmarterTokenAuthenticationError,
)
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.mixins import SmarterHelperMixin, SmarterMiddlewareMixin
from smarter.common.utils import mask_string
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.validators import SmarterValidator

from .const import SMARTER_API_KEY_MAX_LIFETIME_DAYS
from .models import SmarterAuthToken

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.MIDDLEWARE_LOGGING])

if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SMARTER_TOKEN_AUTH):
    logger.debug(
        "is %s",
        SmarterHelperMixin().formatted_state_ready,
    )
else:
    logger.debug(
        "is %s. Enable with Django waffle in the admin console.",
        SmarterHelperMixin().formatted_state_not_ready,
    )


class SmarterTokenAuthenticationMiddleware(SmarterMiddlewareMixin):
    """
    Makes the owner of an API key the user of the API requests that the key sends.

    Django creates one instance when a process starts, because the class is listed in the ``MIDDLEWARE`` setting, after
    Django's own ``AuthenticationMiddleware``. The instance handles every request of the process, so it keeps nothing
    about any of them.

    The owner is the user for the current request only. No session is created, and the user's ``last_login`` doesn't
    change: see :meth:`attach_user`.

    Start with :meth:`process_request`, which makes the decisions. The other methods are its steps:
    :meth:`extract_token`, :meth:`authenticate_request`, :meth:`validate_token_lifetime`, :meth:`attach_user` and
    :meth:`handle_authentication_failure`. The module's docstring follows a request through them.
    """

    sync_capable = True
    async_capable = True

    @property
    def formatted_class_name(self) -> str:
        """
        Return the middleware's dotted class name, formatted for log messages.

        :returns: The formatted name.
        """
        class_name = f"{__name__}.{self.__class__.__name__}"
        return self.formatted_text(class_name)

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Handle a request, in synchronous or asynchronous mode.

        In synchronous mode, a request for a path that deserves amnesty, such as a health check, isn't authenticated.

        :param request: The request.
        :returns: The response, or in asynchronous mode a coroutine that returns it.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return super().__call__(request)

        logger.debug("Request received: %s %s", request.method, request.path)

        return self.process_request(request)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Handle a request in asynchronous mode, running :meth:`process_request` in a thread.

        :param request: The request.
        :returns: The response.
        """
        logger.debug("Request received: %s %s", request.method, request.path)
        # process_request() returns get_response()'s coroutine, in async mode, which must be awaited.
        response = await sync_to_async(self.process_request)(request)
        if inspect.isawaitable(response):
            response = await response
        return response

    def process_request(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Authenticate an API request that has a token in its ``Authorization`` header, and pass it on.

        A request passes through unchanged if the middleware's waffle switch is off, if it is already authenticated or
        has no token, or if its URL isn't an API's. The request of a key that is scoped to one resource passes through
        without a user, so that the view can decide: see
        :class:`~smarter.apps.core.platform.api.token_authentication.SmarterScopedKeyRefused`.

        For any other token, the authentication request signal is sent, and then the success or failure signal.

        :param request: The request. A valid token's owner becomes its user.
        :returns: The next handler's response, which is a coroutine in asynchronous mode. If the token is refused, a
            journaled error response: ``403`` for an address outside the key's allowed networks, and otherwise ``401``.
        :raises ValueError: If the request's URL can't be built.
        """
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SMARTER_TOKEN_AUTH):
            return self.get_response(request)

        request = self.ensure_request_user(request)

        if getattr(request, "auth", None) is not None:
            logger.debug("request already authenticated")
            return self.get_response(request)

        # The header is read first: it is the cheapest check, and most requests (console pages,
        # static files, chat) carry no token, so they skip building and classifying the url.
        authorization_header = self.get_authorization_header(request)

        token = self.extract_token(authorization_header)

        if not token:
            logger.debug("no token authentication detected")
            return self.get_response(request)

        url = self.smarter_build_absolute_uri(request)
        if not isinstance(url, str):
            raise ValueError("Failed to build request URL.")

        logger.debug("processing request: %s", url)

        if not self.is_api_request(url):
            logger.debug("skipping non-api request")
            return self.get_response(request)

        masked_token = mask_string(string=token)

        smarter_token_authentication_request.send(
            sender=self.__class__,
            token=masked_token,
            url=url,
        )

        try:

            user, auth_obj = self.authenticate_request(request)
            self.validate_token_lifetime(user=user, auth_obj=auth_obj)
            self.attach_user(request, user)

            smarter_token_authentication_success.send(
                sender=self.__class__,
                user=request.user,
                token=masked_token,
            )

            logger.debug("authenticated user_id=%s", request.user.pk)

        except SmarterScopedKeyRefused:
            # a key that may call only one resource doesn't become the request's user: the view's
            # own authentication decides, e.g. the Proxy passthrough's, for a key scoped to its Proxy.
            logger.debug("left a scoped key's request to the view's authentication")
            request.auth = None  # type: ignore[attr-defined]
            return self.get_response(request)

        except SmarterAddressRefused as refused:
            # a valid key, from outside its allowed networks: refused, and journaled, as forbidden.
            return self.handle_authentication_failure(
                request=request,
                token=masked_token,
                exc=refused,
                status=HTTPStatus.FORBIDDEN,
            )

        except AuthenticationFailed as auth_failed:

            return self.handle_authentication_failure(
                request=request,
                token=masked_token,
                exc=auth_failed,
            )

        logger.debug("authentication completed")

        return self.get_response(request)

    @staticmethod
    def is_api_request(url: str) -> bool:
        """
        Return whether a url is a Smarter api endpoint.

        :param url: The absolute url.
        :returns: True for an api endpoint.
        """
        return SmarterValidator.is_api_endpoint(url)

    @staticmethod
    def get_authorization_header(request: HttpRequest) -> str:
        """
        Return the request's ``Authorization`` header as a string.

        :param request: The request.
        :returns: The header, or an empty string.
        """
        # DRF's stubs type the request as its Request, but the function only reads request.META.
        auth_header = get_authorization_header(request)  # type: ignore[arg-type]

        if isinstance(auth_header, bytes):
            return auth_header.decode()
        if isinstance(auth_header, (bytes, bytearray)):
            return auth_header.decode()
        if isinstance(auth_header, memoryview):
            return auth_header.tobytes().decode()
        if isinstance(auth_header, str):
            return auth_header
        return ""

    @staticmethod
    def get_auth_prefix() -> str:
        """
        Return knox's ``AUTH_HEADER_PREFIX``, e.g. ``Token``, as a string.

        :returns: The prefix that an ``Authorization`` header's token must follow.
        """
        prefix = knox_settings.AUTH_HEADER_PREFIX

        if isinstance(prefix, bytes):
            return prefix.decode()

        return str(prefix)

    def extract_token(self, authorization_header: str) -> str | None:
        """
        Extract the token from an ``Authorization`` header of the form ``<prefix> <token>``.

        The prefix is compared with knox's ``AUTH_HEADER_PREFIX`` without regard to case.

        :param authorization_header: The header, or an empty string.
        :returns: The token, or None if the header is empty, malformed, or has another prefix.
        """
        if not authorization_header:
            return None

        auth_parts = authorization_header.split()

        if len(auth_parts) != 2:
            return None

        auth_prefix, token = auth_parts

        expected_prefix = self.get_auth_prefix()

        if auth_prefix.lower() != expected_prefix.lower():
            return None

        logger.debug(
            "detected token authentication token=%s",
            mask_string(token),
        )

        return token

    @staticmethod
    def ensure_request_user(request: HttpRequest) -> HttpRequest:
        """
        Set the request's user to an anonymous user when it has none.

        :param request: The request, which is changed in place.
        :returns: The same request.
        """
        if not hasattr(request, "user") or request.user is None:
            request.user = SmarterAnonymousUser()

        return request

    @staticmethod
    def attach_user(request, user: User) -> None:
        """
        Make a token's user the request's user, for this request only.

        It replaces ``django.contrib.auth.login()``, which an api request doesn't need: a token
        authenticates each request by itself. ``login()`` also wrote the user's ``last_login``,
        rotated the session and the CSRF token, and sent ``user_logged_in``, on every api request.

        Both ``request.user`` and the async ``request.auser()`` return the user, as they would
        after a login, e.g. for the logging context middleware.

        :param request: The request.
        :param user: The token's user.
        """
        request.user = user
        request._cached_user = user  # pylint: disable=protected-access

        async def auser() -> User:
            return user

        request.auser = auser

    @staticmethod
    def authenticate_request(request: HttpRequest) -> tuple[User, SmarterAuthToken]:
        """
        Authenticate the request's token with :class:`SmarterTokenAuthentication`, and set ``request.auth``.

        :param request: The request.
        :returns: A tuple of the user and the token.
        :raises AuthenticationFailed: If the token is invalid or has no user.
        """
        logger.debug(
            "called",
        )

        # A middleware sees Django's HttpRequest, which declares no auth, and which DRF's
        # authentication reads as it reads its own Request: by request.META.
        authenticator = SmarterTokenAuthentication()
        request.auth = authenticator  # type: ignore[attr-defined]

        user_auth_tuple = authenticator.authenticate(request)  # type: ignore[arg-type]

        if not user_auth_tuple:
            raise AuthenticationFailed("Authentication backend did not return a user.")

        user, auth_obj = user_auth_tuple

        if not user:
            raise AuthenticationFailed("Authentication backend returned an empty user.")

        return user, auth_obj

    def validate_token_lifetime(
        self,
        user: User,
        auth_obj: SmarterAuthToken,
    ) -> None:
        """
        Log a warning if an API key is older than the recommended maximum age.

        The key isn't refused.

        The maximum is :data:`~smarter.apps.core.drf.const.SMARTER_API_KEY_MAX_LIFETIME_DAYS`.

        :param user: The authenticated user, whose id is logged.
        :param auth_obj: The API key. Any other object that has a ``digest`` is looked up by it.
        """
        digest = getattr(auth_obj, "digest", None)

        if not digest:
            return

        # authenticate_credentials() returns the SmarterAuthToken itself, so there is no need to fetch it again.
        token = auth_obj if isinstance(auth_obj, SmarterAuthToken) else None
        if token is None:
            try:
                token = SmarterAuthToken.objects.get(digest=digest)

            except SmarterAuthToken.DoesNotExist:

                logger.warning(
                    "token digest not found",
                )

                return

        max_age = timedelta(days=SMARTER_API_KEY_MAX_LIFETIME_DAYS)

        if token.created < timezone.now() - max_age:

            logger.warning(
                "token exceeded maximum lifetime user_id=%s max_days=%d",
                user.pk,
                SMARTER_API_KEY_MAX_LIFETIME_DAYS,
            )

    # pylint: disable=W0613
    def handle_authentication_failure(
        self,
        request: HttpRequest,
        token: str | None,
        exc: Exception,
        status: HTTPStatus = HTTPStatus.UNAUTHORIZED,
    ) -> SmarterJournaledJsonErrorResponse:
        """
        Send the authentication failure signal, and return the journaled error response.

        The client learns only that authentication failed, not why, except if a valid key was refused because of its
        address.

        :param request: The request.
        :param token: The masked token, for the signal and the log.
        :param exc: The authentication error.
        :param status: The status of the response: ``403`` for a refused address, and otherwise ``401``.
        :returns: The error response.
        """
        smarter_token_authentication_failure.send(
            sender=self.__class__,
            user=SmarterAnonymousUser(),
            token=token,
            error=exc,
        )

        logger.warning(
            "authentication failed token=%s",
            token,
        )

        message = "Authentication failed."
        if isinstance(exc, SmarterAddressRefused):
            message = str(exc.detail)
        wrapped_exception = SmarterTokenAuthenticationError(message)

        url = self.smarter_build_absolute_uri(request)

        # from_url() raises TypeError on None, so a request without a url has no thing or command.
        thing = None
        command = None
        if url is not None:
            thing = SAMKinds.from_url(url)
            command = SmarterJournalCliCommands.from_url(url)

        return SmarterJournaledJsonErrorResponse(
            request=request,
            e=wrapped_exception,
            thing=thing,
            command=command,  # type: ignore[arg-type]
            status=status,
            stack_trace=traceback.format_exc(),
        )
