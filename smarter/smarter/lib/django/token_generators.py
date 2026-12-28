"""
Links that sign in or identify a user without a password, and expire after a limited time.

The platform emails such links to activate an account and to reset a password. A link contains the encoded primary key
of the user, and a token that proves that the platform created it. The token is a signature with Django's
``SECRET_KEY``, so nothing is stored in the database. It becomes invalid in the following cases:

- its validity period, by default one day, has ended
- the user has signed in, or has changed their password or email address since the link was created, because the
  signature includes these values

:class:`ExpiringTokenGenerator` creates and validates the links:

.. code-block:: python

    generator = ExpiringTokenGenerator()
    url = generator.encode_link(request, user, "account:password_reset_link")

    try:
        user = generator.decode_link(uidb64, token)
    except SmarterTokenError:
        ...  # the link is invalid or has expired

:mod:`smarter.apps.core.account.auth.email_links` uses it for the emails of the platform.
"""

from typing import Union
from urllib.parse import urlparse

from django.contrib.auth.models import User
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.contrib.sites.shortcuts import get_current_site
from django.http import HttpRequest
from django.utils.encoding import force_bytes
from django.utils.http import (
    base36_to_int,
    urlsafe_base64_decode,
    urlsafe_base64_encode,
)
from rest_framework.request import Request

from smarter.common.exceptions import SmarterException

from .shortcuts import reverse

DEFAULT_LINK_EXPIRATION = 86400
"""The default validity period of a link, in seconds (one day)."""

SmarterRequest = Union[HttpRequest, Request]
"""A request of Django or of Django REST Framework."""


class SmarterTokenError(SmarterException):
    """
    The base class of the exceptions that :meth:`ExpiringTokenGenerator.validate` raises.

    Catch this class to handle every reason for which a link can be invalid. The subclasses distinguish them, e.g. to
    tell the user that a link has expired. The cli api responds with ``403 Forbidden``.
    """


class SmarterTokenParseError(SmarterTokenError):
    """
    Raised if a token doesn't consist of two parts separated by a hyphen.

    A common cause is an email client that truncated the link.
    """


class SmarterTokenConversionError(SmarterTokenError):
    """Raised if the first part of a token, its timestamp, isn't a base36 number."""


class SmarterTokenExpiredError(SmarterTokenError):
    """Raised if a token is genuine, but older than the validity period of the generator."""


class SmarterTokenIntegrityError(SmarterTokenError):
    """
    Raised if the signature of a token doesn't match the user.

    Either the token wasn't created for this user, or the user has signed in or changed their password or email address
    since then.
    """


class ExpiringTokenGenerator(PasswordResetTokenGenerator):
    """
    Create and validate tokens that prove the identity of a user, and the links that contain them.

    It extends Django's ``PasswordResetTokenGenerator``, which has a single validity period for the entire project, the
    ``PASSWORD_RESET_TIMEOUT`` setting. Each instance of this class can have a shorter one. It also creates and parses
    complete links, and reports the reason why a token is invalid with an exception.

    :param expiration: The validity period of a token, in seconds. Django's setting, by default three days, is the
        maximum.
    """

    def __init__(self, expiration: int = DEFAULT_LINK_EXPIRATION):
        """
        Initialize the generator.

        :param expiration: The validity period of a token, in seconds.
        """
        self.expiration = expiration
        super().__init__()

    def user_to_uidb64(self, user: User) -> str:
        """
        Encode the primary key of a user for use in a url.

        The encoding isn't a form of encryption. Only the token proves that a link is genuine.

        :param user: The user.
        :returns: The primary key as URL-safe base64, e.g. ``Mjc`` for 27.
        """
        return urlsafe_base64_encode(force_bytes(user.pk))

    def uidb64_to_user(self, uidb64: str) -> User:
        """
        Return the user with a given encoded primary key.

        :param uidb64: The primary key, encoded as URL-safe base64.
        :returns: The user.
        :raises User.DoesNotExist: If the user doesn't exist.
        """
        uid = urlsafe_base64_decode(uidb64).decode()
        return User.objects.get(pk=uid)

    def encode_link(self, request: SmarterRequest, user: User, reverse_link: str) -> str:
        """
        Create an absolute URL that contains a token for a user.

        The scheme is taken from the ``X-Forwarded-Proto`` header, or otherwise from the request.

        :param request: The request, from which the scheme and the domain of the current site are determined.
        :param user: The user.
        :param reverse_link: The name of the URL pattern, which must have the parameters ``uidb64`` and ``token``.
        :returns: The URL.
        """
        token = self.make_token(user=user)
        domain = get_current_site(request).domain
        uid = self.user_to_uidb64(user)
        slug = reverse(reverse_link, kwargs={"uidb64": uid, "token": token})

        # try to determine the protocol (http or https) from the originating
        # request. default to https if it cannot be determined
        try:
            proto_header = request.META.get("HTTP_X_FORWARDED_PROTO")
            if proto_header:
                protocol = proto_header.split(",")[0].strip()
            elif hasattr(request, "is_secure") and request.is_secure():
                protocol = "https"
            else:
                protocol = "http"
        # pylint: disable=broad-except
        except Exception:
            protocol = "https"

        url = protocol + "://" + domain + slug
        return url

    def decode_link(self, uidb64: str, token: str) -> User:
        """
        Validate the token of a link, and return its user.

        :param uidb64: The primary key of the user, encoded as URL-safe base64.
        :param token: The token.
        :returns: The user.
        :raises User.DoesNotExist: If the user doesn't exist.
        :raises SmarterTokenError: If the token is malformed, invalid or expired.
        """
        user = self.uidb64_to_user(uidb64)
        self.validate(user, token)
        return user

    def parse_link(self, url: str) -> tuple[User, str]:
        """
        Extract the user and the token from a link that :meth:`encode_link` created.

        The token isn't validated.

        :param url: The link, whose last two path segments are the encoded primary key and the token.
        :returns: The user and the token.
        :raises User.DoesNotExist: If the user doesn't exist.
        """
        parsed_url = urlparse(url)
        path_parts = parsed_url.path.strip("/").split("/")
        uidb64 = path_parts[-2]
        uid = urlsafe_base64_decode(uidb64).decode()
        user = User.objects.get(pk=uid)
        token = path_parts[-1]
        return user, token

    def get_timestamp(self) -> int:
        """
        Return the current time in the format of the timestamps in Django's tokens.

        :returns: The number of seconds since January 1, 2001.
        """
        now = self._now()
        return self._num_seconds(now)

    def token_age(self, timestamp: int) -> int:
        """
        Return the time since a token was created.

        :param timestamp: The first part of the token, decoded from base36.
        :returns: The age, in seconds.
        """
        current_time = self.get_timestamp()
        age = current_time - timestamp
        return age

    def validate(self, user: User, token: str) -> bool:
        """
        Verify that a token was created for a user, and hasn't expired.

        :param user: The user.
        :param token: The token.
        :returns: True. An invalid token always raises an exception.
        :raises SmarterTokenParseError: If the token doesn't consist of two parts separated by a hyphen.
        :raises SmarterTokenIntegrityError: If the token isn't valid for the user.
        :raises SmarterTokenConversionError: If the timestamp isn't a valid base36 number.
        :raises SmarterTokenExpiredError: If the token has expired.
        """
        # Ensure token contains exactly one dash and two parts
        parts = token.split("-")
        if len(parts) != 2:
            raise SmarterTokenParseError("Token is not properly formed. It should contain one dash and two parts.")

        if not self.check_token(user, token):
            raise SmarterTokenIntegrityError("Token is invalid.")

        timestamp_b36 = parts[0]

        try:
            timestamp = base36_to_int(timestamp_b36)
        except ValueError as exc:
            raise SmarterTokenConversionError("Token is invalid.") from exc

        age = self.token_age(timestamp)
        if age > self.expiration:
            raise SmarterTokenExpiredError("Token has expired.")

        return True
