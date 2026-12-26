"""
Authentication with a Smarter API key: how the platform knows which user a program acts for.

A person signs in to the web console with a password. A program, such as a school's attendance app or a CI pipeline,
sends an API key with every request instead, in the header ``Authorization: Token <key>``. The key belongs to a user,
and the request has that user's permissions. A key can be lost or stolen, so its owner can deactivate it, let it expire,
restrict it to one resource, or restrict it to the addresses of their own servers. This module enforces all of that.

It extends the token authentication of `django-rest-knox <https://jazzband.github.io/django-rest-knox/>`__, which stores
only a digest of each key.

**What it provides**

- :class:`SmarterTokenAuthentication` checks a key. It is the default authentication of every DRF view, and the
  middleware and the MCP server call it too.
- :class:`SmarterScopedKeyRefused` and :class:`SmarterAddressRefused` say that a genuine key was used in the wrong
  place.
- :class:`SmarterTokenAuthenticationError` is the error that a refused client receives in the JSON response.
- :class:`SmarterAnonymousUser` stands for the user of a request that has none.
- :func:`authenticated_api_key` returns the key of a request that has been authenticated.
- :func:`smarter_auth_token_model` returns the model of the keys.

**How it works**

For example, a script lists the LLMClients of its user:

1. The middleware :class:`~smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware` finds a token in the
   request's header, and calls :meth:`SmarterTokenAuthentication.authenticate`.
2. Knox looks for the key's digest, and refuses a key that doesn't exist or has expired.
3. The class then checks that the key is active, that it isn't limited to one resource, and that the request comes from
   one of its allowed networks. It records when the key was used.
4. The result is kept on the request, because the view authenticates the request again. The view receives the same user
   and key without another query.
5. If the script prompts an LLMClient, the LLMClient's view asks :func:`authenticated_api_key` for the key, so that the
   charge is recorded against the key as well as the user.

**Rules**

- A refused key is answered with ``401 Unauthorized``. A valid key from an address outside its allowed networks is
  answered with ``403 Forbidden``.
- A log entry contains a user's id, never their name, and never the plaintext of a key.
- The model of the keys belongs to an app that is built on this one, so the module looks it up by name instead of
  importing it.

**Where the rest is**

- The key, with its fields and its expiry, is :class:`~smarter.apps.core.drf.models.SmarterAuthToken`.
- A Proxy's callers may send their key in other headers, and may use a key that is limited to that Proxy:
  :mod:`smarter.apps.backoffice.proxy.authentication`.
"""

from __future__ import annotations

from hmac import compare_digest
from http import HTTPStatus
from typing import TYPE_CHECKING, Union

from django.apps import apps
from django.contrib.auth.models import AnonymousUser, User
from django.http import HttpRequest
from django.utils import timezone
from knox import crypto
from knox.auth import TokenAuthentication
from knox.settings import CONSTANTS
from rest_framework.authentication import get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from smarter.common.exceptions import SmarterException
from smarter.common.mixins import SmarterHelperMixin
from smarter.common.mixins.middleware_mixin import trusted_client_ip
from smarter.common.utils import mask_string
from smarter.lib import logging
from smarter.lib.django import waffle

from .signals import (
    smarter_token_authentication_failure,
    smarter_token_authentication_request,
    smarter_token_authentication_success,
)

if TYPE_CHECKING:
    from smarter.apps.core.drf.models import SmarterAuthToken


def smarter_auth_token_model() -> type[SmarterAuthToken]:
    """
    Return the model of the API keys, :class:`~smarter.apps.core.drf.models.SmarterAuthToken`.

    It is looked up by name, because its app is built on this one and can't be imported here.

    :returns: The model class.
    """
    model: type[SmarterAuthToken] = apps.get_model("drf", "SmarterAuthToken")
    return model


# pylint: disable=W0613
def should_log(level: int) -> bool:
    """
    Return whether this module logs, which it does while the ``API_LOGGING`` waffle switch is active.

    :param level: The log level, which is ignored.
    :returns: True if the switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.API_LOGGING)


RequestType = Union[HttpRequest, Request]
"""A Django request, or DRF's wrapper of one."""

AUTHENTICATED_TOKEN_ATTRIBUTE = "_smarter_authenticated_token"
"""
The Django request's attribute that keeps its token's authentication: the token, its user and its api key.

See :meth:`SmarterTokenAuthentication.remembered`.
"""

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SmarterTokenAuthenticationError(SmarterException):
    """
    The error that a client receives in the JSON response when its API key was refused.

    The middleware :class:`~smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware` creates it when
    authentication fails, and returns it in a
    :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonErrorResponse`, the same format as any other error of
    the API. It is put in the response, not raised.

    Its message is deliberately vague. A client whose key is unknown, inactive or expired learns only that
    authentication failed, so that a stranger who tries keys can't tell which of them exist. If a valid key was used
    from an address outside its allowed networks, the message says so, because its owner needs to know what to fix. The
    log has the real cause.
    """

    @property
    def get_formatted_err_message(self):
        """
        Return the words that introduce an error of this class.

        :returns: The prefix of the error's message.
        """
        return "Smarter Token Authentication error"


class SmarterScopedKeyRefused(AuthenticationFailed):
    """
    A genuine API key was refused because it may call only one resource, and this isn't an endpoint that knows which.

    A teacher can issue a key that works for one Proxy and nothing else, so that a student who receives it can't manage
    the account's other resources. The key's ``resource_scope`` names that Proxy. Everywhere else, the key must be
    refused.

    :meth:`SmarterTokenAuthentication.check_scope` raises it, unless the endpoint accepts such keys
    (:attr:`SmarterTokenAuthentication.allow_scoped`). The middleware
    :class:`~smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware` catches it, and passes the request
    on without a user, so that the view makes the decision. The Proxy's view accepts the key if the Proxy is its own.
    Any other view authenticates the request again, and answers ``401 Unauthorized``.
    """

    default_detail = "This API key may only call the resource it was issued for."


class SmarterAddressRefused(AuthenticationFailed):
    """
    A genuine API key was refused because of where the request came from.

    An organization can limit a key to the addresses of its own servers, so that a stolen key is useless elsewhere. The
    key's ``allowed_networks`` lists them. :meth:`SmarterTokenAuthentication.check_address` raises this error when the
    client's address is outside the list, or isn't known.

    The answer is ``403 Forbidden``, unlike the ``401 Unauthorized`` of every other refused key: the key is valid, and
    sending it again won't help. The client is told the reason. Its address is personal data, so the log identifies the
    key instead.
    """

    status_code = HTTPStatus.FORBIDDEN
    default_detail = "This API key may not be used from this address."


# pylint: disable=W0223
class SmarterAnonymousUser(AnonymousUser):
    """
    The user of a request that no key or session has authenticated.

    Code that handles a request can expect it to have a user. When nobody is signed in, that is Django's
    ``AnonymousUser``, and this class is Smarter's version of it. It has no id and no permissions, and its
    ``is_authenticated`` is False.

    The middleware :class:`~smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware` gives it to a request
    that has no user, and :class:`~smarter.apps.core.account.mixins.account.AccountMixin` uses it when a key fails. It
    is also the user in the signal that reports an unknown key.

    **Fields**

    - ``smarter``: the dotted path of this class, which tells a developer that Smarter, not Django, created the object.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.smarter = f"{__name__}.{SmarterAnonymousUser.__name__}"


class SmarterTokenAuthentication(TokenAuthentication, SmarterHelperMixin):
    """
    Checks the API key that a program sends with a request, and returns the user whom the key belongs to.

    It is the default authentication of Smarter's REST API, so most views use it without naming it. The key arrives in
    the header ``Authorization: Token <key>``. Knox, the library that this class extends, refuses a key that doesn't
    exist or has expired. This class refuses three more:

    - **An inactive key.** Its owner or an administrator turned it off.
    - **A scoped key**, which may call one resource only, unless the endpoint accepts such keys. See
      :meth:`check_scope`.
    - **A key used from the wrong place**, when the key has allowed networks. See :meth:`check_address`.

    An accepted key is recorded as used, to within a minute, so that its owner can find the keys that nobody uses any
    more. Each check sends the signals of :mod:`smarter.apps.core.platform.api.signals`, from which the log is written.

    **How to call it**

    - A DRF view lists the class in ``authentication_classes``, and DRF calls :meth:`authenticate`.
    - Code that has a request and its token calls :meth:`authenticate_for_request`.
    - Code that found the key elsewhere, such as in another header, creates an instance with the ``client_address``, and
      calls :meth:`authenticate_credentials`.

    The first two keep their result on the request, so that the middleware and the view check the same key only once.

    **Fields**

    - :attr:`client_address`: the address that the request came from.
    - :attr:`allow_scoped`: whether scoped keys are accepted. A subclass that sets it to True must check the scope
      itself, as :class:`~smarter.apps.backoffice.proxy.authentication.SmarterProxyTokenAuthentication` does for a
      Proxy.
    """

    client_address: str | None = None
    """
    The request's client address, for a key's allowed networks (:meth:`check_address`), or None if there is no request.

    :meth:`authenticate` and :meth:`authenticate_for_request` set it from the request. A caller that calls
    :meth:`authenticate_credentials` itself passes it to the constructor.
    """

    allow_scoped: bool = False
    """
    Whether a key with a resource scope authenticates.

    A subclass that allows them checks
    :meth:`~smarter.apps.core.drf.models.SmarterAuthToken.allows` itself, as the Proxy passthrough does.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class's name, formatted for a log entry.

        :returns: The dotted path of the class, formatted.
        """
        class_name = f"{__name__}.{SmarterTokenAuthentication.__name__}"
        return self.formatted_text(class_name)

    def __init__(self, *args, client_address: str | None = None, **kwargs):
        """
        Initialize the authentication backend.

        :param args: Passed to knox's ``TokenAuthentication``.
        :param client_address: The request's client address, from
            :func:`~smarter.common.mixins.middleware_mixin.trusted_client_ip`, for a caller that calls
            :meth:`authenticate_credentials` itself.
        :param kwargs: Passed to knox's ``TokenAuthentication``.
        """
        super().__init__(*args, **kwargs)
        self.client_address = client_address
        logger.debug(
            "called args: %s, kwargs: %s",
            args,
            kwargs,
        )

    @staticmethod
    def remembered(request: RequestType | None, token: bytes) -> tuple[User, SmarterAuthToken] | None:
        """
        Return the user and api key that ``token`` was already authenticated as for this request.

        Several layers authenticate the same request's token: the token middleware, the CSRF
        middleware's request classification, :class:`~smarter.apps.core.account.mixins.account.AccountMixin` and
        DRF's own authentication classes. The first success is kept on the Django request, so that
        the others don't repeat the database lookups and writes. It lives only as long as the request.

        :param request: The request, a Django request or DRF's wrapper of one, or None.
        :param token: The token from the request's ``Authorization`` header.
        :returns: The user and api key, or None if this token wasn't authenticated for this request.
        """
        if request is None:
            return None
        django_request = getattr(request, "_request", request)
        authenticated = getattr(django_request, AUTHENTICATED_TOKEN_ATTRIBUTE, None)
        if authenticated is None:
            return None
        authenticated_token, user, smarter_auth_token = authenticated
        if not compare_digest(authenticated_token, token):
            return None
        return user, smarter_auth_token

    @staticmethod
    def remember(request: RequestType | None, token: bytes, user: User, smarter_auth_token: SmarterAuthToken) -> None:
        """
        Keep a successful authentication on the Django request, for :meth:`remembered`.

        :param request: The request, a Django request or DRF's wrapper of one, or None.
        :param token: The token from the request's ``Authorization`` header.
        :param user: The token's user.
        :param smarter_auth_token: The token's api key.
        """
        if request is None:
            return
        django_request = getattr(request, "_request", request)
        authenticated = (token, user, smarter_auth_token)
        setattr(django_request, AUTHENTICATED_TOKEN_ATTRIBUTE, authenticated)

    @classmethod
    def authenticate_for_request(cls, request: RequestType | None, token: bytes) -> tuple[User, SmarterAuthToken]:
        """
        Authenticate a token that a request carries, once per request.

        :param request: The request that carries the token, or None if there is none.
        :param token: The token from the request's ``Authorization`` header.
        :returns: The authenticated user, and their API key.
        :raises AuthenticationFailed: As :meth:`authenticate_credentials` does.
        :raises SmarterScopedKeyRefused: If the key is scoped, and :attr:`allow_scoped` is False.
        """
        client_address = None
        if request is not None:
            client_address = trusted_client_ip(getattr(request, "_request", request))
        authentication = cls(client_address=client_address)
        remembered = cls.remembered(request, token)
        if remembered is not None:
            authentication.check_scope(*remembered)
            return remembered
        user, smarter_auth_token = authentication.authenticate_credentials(token)
        cls.remember(request, token, user, smarter_auth_token)
        return user, smarter_auth_token

    def authenticate(self, request: Request) -> tuple[User, SmarterAuthToken] | None:
        """
        Authenticate a request's ``Authorization: Token ...`` header, as knox does, once per request.

        A token that was already authenticated for this request (see :meth:`remembered`) is not
        authenticated again.

        :param request: The request.
        :returns: The user and api key, or None if the request has no token header.
        :raises AuthenticationFailed: If the header is malformed, or the token fails.
        """
        self.client_address = trusted_client_ip(getattr(request, "_request", request))
        header_parts = get_authorization_header(request).split()
        token = None
        if len(header_parts) == 2:
            token = header_parts[1]
        if token is not None:
            remembered = self.remembered(request, token)
            if remembered is not None:
                self.check_scope(*remembered)
                return remembered

        user_auth_tuple = super().authenticate(request)
        if user_auth_tuple is None:
            return None
        if token is not None:
            user, smarter_auth_token = user_auth_tuple
            self.remember(request, token, user, smarter_auth_token)
        return user_auth_tuple

    def check_scope(self, user: User, smarter_auth_token: SmarterAuthToken) -> None:
        """
        Refuse a key with a resource scope, unless this authentication allows them.

        :param user: The key's user.
        :param smarter_auth_token: The key.
        :raises SmarterScopedKeyRefused: If the key is scoped and :attr:`allow_scoped` is False.
        """
        if not smarter_auth_token.is_scoped:
            return
        if self.allow_scoped:
            return
        error = SmarterScopedKeyRefused()
        smarter_token_authentication_failure.send(
            sender=self.__class__,
            user=user,
            token=mask_string(str(smarter_auth_token.key_id)),
            error=error,
        )
        logger.warning(
            "refused key %s of user_id=%s: it is scoped to one resource",
            smarter_auth_token.key_id,
            user.pk,
        )
        raise error

    def check_address(self, user: User, smarter_auth_token: SmarterAuthToken) -> None:
        """
        Refuse a key with allowed networks from an address outside them, or from an unknown one.

        :param user: The key's user.
        :param smarter_auth_token: The key.
        :raises SmarterAddressRefused: If the key has allowed networks and :attr:`client_address` isn't in them.
        """
        if smarter_auth_token.allows_address(self.client_address):
            return
        error = SmarterAddressRefused()
        smarter_token_authentication_failure.send(
            sender=self.__class__,
            user=user,
            token=mask_string(str(smarter_auth_token.key_id)),
            error=error,
        )
        # the address is personal data, so it isn't logged: the key's id says which allowlist to check.
        logger.warning(
            "refused key %s of user_id=%s: the request's address is outside its allowed networks",
            smarter_auth_token.key_id,
            user.pk,
        )
        raise error

    def authenticate_credentials(self, token: bytes) -> tuple[User, SmarterAuthToken]:
        """
        Authenticate a token as knox does, then check that the token is active, unscoped, and used from its networks.

        Knox refuses an unknown or expired key. A key with a
        :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.resource_scope` may call only that resource, so it is
        refused here, unless :attr:`allow_scoped` is True (see :meth:`check_scope`). A key with
        :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.allowed_networks` is refused from any other address,
        before its use is recorded (see :meth:`check_address`).

        The method sends the token authentication request signal, and then the success or the failure signal. On
        success, it updates the key's ``last_used_at``, at most once per
        :data:`~smarter.apps.core.drf.models.LAST_USED_RESOLUTION`, with a queryset update.

        Its log entries identify the user by id: ``str(User)`` is the username, which is often a person's name.

        :param token: The token from the request's ``Authorization`` header.
        :returns: The authenticated user, and their API key.
        :raises AuthenticationFailed: If the token is not bytes, if knox can't authenticate it, or if the key is not
            active.
        :raises SmarterScopedKeyRefused: If the key is scoped, and :attr:`allow_scoped` is False.
        :raises SmarterAddressRefused: If the key has allowed networks, and :attr:`client_address` isn't in them.
        """
        logger.debug("called with token: %s", mask_string(token))
        if not isinstance(token, bytes):
            logger.warning(
                "invalid token type: %s. Expected bytes.",
                type(token),
            )
            raise AuthenticationFailed("Invalid token type. Expected bytes")
        masked_token = mask_string(string=token.decode())
        smarter_token_authentication_request.send(sender=self.__class__, token=masked_token, url=None)
        logger.debug("%s", masked_token)
        try:
            user, auth_token = super().authenticate_credentials(token)
            logger.debug(
                "retrieved user_id=%s of type %s for token: %s",
                user.pk,
                type(user),
                masked_token,
            )
        except AuthenticationFailed as e:
            smarter_token_authentication_failure.send(
                sender=self.__class__, user=SmarterAnonymousUser(), token=masked_token, error=e
            )
            raise

        # next, we need to ensure that the token is active, otherwise
        # we should raise an exception that exactly matches the one
        # raised by the default token authentication
        # By primary key: knox's digest, which is unique, unlike token_key, an 8-character prefix.
        smarter_auth_token = smarter_auth_token_model().objects.get(pk=auth_token.pk)
        if not smarter_auth_token.is_active:
            error = AuthenticationFailed("Api key is not activated.")
            smarter_token_authentication_failure.send(
                sender=self.__class__,
                user=user,
                token=masked_token,
                error=error,
            )
            logger.warning(
                "token is not active for user_id=%s, token: %s",
                user.pk,
                masked_token,
            )
            raise error

        self.check_scope(user, smarter_auth_token)
        self.check_address(user, smarter_auth_token)

        # update the last used time for the token, at most once per LAST_USED_RESOLUTION, since
        # every request is authenticated. A queryset update, rather than save(), so that
        # authenticating a request doesn't invalidate and reload the token's cached objects.
        now = timezone.now()
        if smarter_auth_token.last_used_is_stale(now):
            smarter_auth_token.last_used_at = now
            smarter_auth_token_model().objects.filter(pk=smarter_auth_token.pk).update(last_used_at=now)

        # if the token is active, we can return the user and token as a tuple
        # exactly as the default token authentication does.
        smarter_token_authentication_success.send(
            sender=self.__class__,
            user=user,
            token=masked_token,
        )
        logger.info("authenticated user_id=%s", user.pk)
        return (user, smarter_auth_token)

    @classmethod
    def get_user_from_request(cls, request: Request) -> User | SmarterAnonymousUser:
        """
        Return the user of the active key in a request's ``Authorization: Token ...`` header.

        It only identifies the user. It checks that the key exists and is active. The key's expiry, scope and allowed
        networks are checked by :meth:`authenticate`, which is what an endpoint must use to admit a request. This method
        sends no signals, and leaves ``last_used_at`` unchanged.

        :param request: The request.
        :returns: The key's user, or a :class:`SmarterAnonymousUser` if the header has no active key.
        """
        logger.debug("called with request: %s", request)

        auth_header = request.META.get("HTTP_AUTHORIZATION")
        if not auth_header or not auth_header.startswith("Token "):
            logger.warning(
                "no valid Token authorization header found. Returning SmarterAnonymousUser.",
            )
            return SmarterAnonymousUser()
        token = auth_header.split("Token ")[1].strip()
        # As knox does: token_key holds only the token's first characters, so the
        # token is looked up by them, and verified by comparing its hash with the digest.
        digest = crypto.hash_token(token)
        for auth_token in smarter_auth_token_model().objects.filter(token_key=token[: CONSTANTS.TOKEN_KEY_LENGTH]):
            if compare_digest(digest, auth_token.digest) and auth_token.is_active:
                # never log token_key: it is the first characters of the token itself.
                logger.debug(
                    "retrieved user_id=%s for token: %s",
                    auth_token.user_id,
                    auth_token.identifier,
                )
                return auth_token.user
        logger.warning(
            "failed to retrieve an active token for token: %s. Returning SmarterAnonymousUser.",
            mask_string(token),
        )
        return SmarterAnonymousUser()


def authenticated_api_key(request: RequestType | None) -> SmarterAuthToken | None:
    """
    Return the Smarter API key that authenticated a request, e.g. to charge a prompt to it too.

    :param request: The request, a Django request or DRF's wrapper of one, or None.
    :returns: The key, or None if no key authenticated the request, e.g. a web console session's.
    """
    if request is None:
        return None
    auth = getattr(request, "auth", None)
    if isinstance(auth, smarter_auth_token_model()):
        return auth
    django_request = getattr(request, "_request", request)
    authenticated = getattr(django_request, AUTHENTICATED_TOKEN_ATTRIBUTE, None)
    if authenticated is None:
        return None
    _, _, smarter_auth_token = authenticated
    return smarter_auth_token
