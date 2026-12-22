"""
Knox TokenAuthentication subclass that checks if the token is active.

The token model, :class:`~smarter.apps.core.drf.models.SmarterAuthToken`, belongs to the drf app, which is built on
the account app, which is built on this one, so this module looks the model up by name (:func:`smarter_auth_token_model`).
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

from smarter.apps.core.platform.api.signals import (
    smarter_token_authentication_failure,
    smarter_token_authentication_request,
    smarter_token_authentication_success,
)
from smarter.common.exceptions import SmarterException
from smarter.common.mixins import SmarterHelperMixin
from smarter.common.mixins.middleware_mixin import trusted_client_ip
from smarter.common.utils import mask_string
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches

if TYPE_CHECKING:
    from smarter.apps.core.drf.models import SmarterAuthToken


def smarter_auth_token_model() -> type[SmarterAuthToken]:
    """
    Return the token model, :class:`~smarter.apps.core.drf.models.SmarterAuthToken`, looked up by name.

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
    return waffle.switch_is_active(SmarterWaffleSwitches.API_LOGGING)


RequestType = Union[HttpRequest, Request]
"""A Django request, or DRF's wrapper of one."""

AUTHENTICATED_TOKEN_ATTRIBUTE = "_smarter_authenticated_token"
"""
The Django request's attribute that keeps its token's authentication: the token, its user and its api key.

See :meth:`SmarterTokenAuthentication.remembered`.
"""

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SmarterTokenAuthenticationError(SmarterException):
    """Base class for all SmarterTokenAuthentication errors."""

    @property
    def get_formatted_err_message(self):
        """The error message prefix of token authentication errors."""
        return "Smarter Token Authentication error"


class SmarterScopedKeyRefused(AuthenticationFailed):
    """
    A key with a resource scope was used where only unscoped keys authenticate.

    The token middleware lets such a request through unauthenticated, so that the view's own
    authentication decides, e.g. the Proxy passthrough's, which allows a key scoped to its Proxy.
    """

    default_detail = "This API key may only call the resource it was issued for."


class SmarterAddressRefused(AuthenticationFailed):
    """
    A key with allowed networks was used from an address outside them, or from an unknown address.

    It answers 403: the key is valid, but not from here.
    """

    status_code = HTTPStatus.FORBIDDEN
    default_detail = "This API key may not be used from this address."


# pylint: disable=W0223
class SmarterAnonymousUser(AnonymousUser):
    """AnonymousUser subclass for SmarterTokenAuthenticationMiddleware logging purposes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.smarter = f"{__name__}.{SmarterAnonymousUser.__name__}"


class SmarterTokenAuthentication(TokenAuthentication, SmarterHelperMixin):
    """
    Django REST Framework (DRF) knox TokenAuthentication that also checks that the token is active.

    This subclass adds:

    - a check of the token's ``is_active`` field, so that tokens can be disabled
    - Django signals for token authentication events
    - logging
    - an update of the token's ``last_used_at`` when it is used

    Authentication raises :class:`~rest_framework.exceptions.AuthenticationFailed` for any failure
    to authenticate the request's token.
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
        """Return the formatted class name for logging purposes."""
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
        middleware's request classification, :class:`~smarter.apps.core.account.mixins.AccountMixin` and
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
        :returns: A tuple of the authenticated user and their :class:`SmarterAuthToken`.
        :raises AuthenticationFailed: As :meth:`authenticate_credentials` does.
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

        A key with a :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.resource_scope` may call only
        that resource, so it is refused here, unless :attr:`allow_scoped` (see :meth:`check_scope`).
        A key with :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.allowed_networks` is refused from any
        other address, before its use is recorded (see :meth:`check_address`).
        Knox refuses an expired key.

        Sends the token authentication request signal, and the success or failure signal. On
        success, it updates the token's ``last_used_at`` at most once per
        ``SmarterAuthToken.LAST_USED_RESOLUTION``, with a queryset update.

        Its log entries identify the token's user by id: ``str(User)`` is the username, which is
        often a person's name.

        :param token: The token from the request's ``Authorization`` header.
        :returns: A tuple of the authenticated user and their :class:`SmarterAuthToken`.
        :raises AuthenticationFailed: If the token is not bytes, if knox can't authenticate it, if
            the token is not active, or if it is scoped and :attr:`allow_scoped` is False.
        :raises SmarterAddressRefused: If the key has allowed networks and :attr:`client_address` isn't in them.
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
        Return the user of the active token in a request's ``Authorization: Token ...`` header.

        Unlike :meth:`authenticate_credentials`, this sends no signals, and doesn't update the
        token's ``last_used_at``.

        :param request: The request.
        :returns: The token's user if the token is valid and active, otherwise a
            :class:`SmarterAnonymousUser`.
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
