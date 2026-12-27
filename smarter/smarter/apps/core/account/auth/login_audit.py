"""
The log of failed sign-ins to the web console, which identifies the user without revealing their email address.

Support staff need to find out why a user can't sign in, but people sometimes type their password into the email field,
and the platform's logs are stored and searched. The text that a person typed is therefore never logged. Each failure is
logged as one line that contains the reason (:class:`LoginFailure`) and a keyed hash of the email address
(:func:`login_identity`).

**How it works**

:func:`~smarter.apps.core.account.auth.sign_in.sign_in_with_email` calls :func:`log_login_failure`. To help a user, a
person computes the same hash from the user's verified address, and searches the logs for it:

.. code-block:: python

    from smarter.apps.core.account.auth.login_audit import login_identity

    login_identity("user@example.com")  # e.g. 'a3f09c41d27e5b18'

The hash is keyed with the platform's ``SECRET_KEY``. Without that key, it can't be matched against a list of known
addresses, and the same address has a different hash on each platform.

Failures are logged at WARNING, so they appear whether or not the account app's logging switch is active.
"""

from enum import StrEnum
from typing import Optional

from django.utils.crypto import salted_hmac

from smarter.apps.core.account.models import User
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

LOGIN_IDENTITY_SALT = "smarter.apps.core.account.auth.login_audit.login_identity"
"""
The salt of the hash that :func:`login_identity` computes.

If it changes, every address gets a new identity, and older log lines can no longer be found.
"""

LOGIN_IDENTITY_LENGTH = 16
"""The length of the result of :func:`login_identity`, in hexadecimal characters."""


class LoginFailure(StrEnum):
    """
    The reason why a sign-in failed, as it is written to the log of failed sign-ins.

    :func:`log_login_failure` writes one of these values with each failed sign-in, so that support staff can explain to
    a user why they can't sign in. For example, ``no_password`` means that the user should sign in with Google or GitHub
    instead.

    The reason appears only in the log. The sign-in page doesn't show it, because it would reveal which email addresses
    have accounts. The page tells a user only two things, and only after a correct password: that they still have to
    follow the activation link, or that their subscription is inactive. :func:`password_failure` chooses the reason when
    the user exists.
    """

    INVALID_FORM = "invalid_form"
    """The form was incomplete, or its email address was not valid."""

    UNKNOWN_ACCOUNT = "unknown_account"
    """No user has the email address."""

    INACTIVE_ACCOUNT = "inactive_account"
    """The user exists but is not active."""

    INACTIVE_SUBSCRIPTION = "inactive_subscription"
    """The password is correct, but the user's subscription to a hosted platform is not active."""

    NO_PASSWORD = "no_password"
    """The user has no password, e.g. because they signed up with Google or GitHub."""

    WRONG_PASSWORD = "wrong_password"
    """The user is active and has a password, and the password did not match."""

    ERROR = "error"
    """The sign-in raised an exception."""


def login_identity(email: Optional[str]) -> str:
    """
    Return the identity of an email address in the audit log: a keyed hash of it.

    The address is stripped and lower cased first, so that the same address typed
    differently has the same identity.

    :param email: The email address, as typed or as stored.
    :returns: :data:`LOGIN_IDENTITY_LENGTH` hexadecimal characters, or ``"none"`` if there is no address.
    """
    normalized = (email or "").strip().lower()
    if not normalized:
        return "none"
    return salted_hmac(LOGIN_IDENTITY_SALT, normalized, algorithm="sha256").hexdigest()[:LOGIN_IDENTITY_LENGTH]


def password_failure(user: User) -> LoginFailure:
    """
    Return the reason why an existing user's password was not accepted.

    Django's ``ModelBackend`` rejects an inactive user, and a user without a usable password, in the same way as a wrong
    password. This function examines the user to distinguish these cases.

    :param user: The user whose sign-in failed.
    :returns: The reason.
    """
    if not user.is_active:
        return LoginFailure.INACTIVE_ACCOUNT
    if not user.has_usable_password():
        return LoginFailure.NO_PASSWORD
    return LoginFailure.WRONG_PASSWORD


def log_login_failure(email: Optional[str], failure: LoginFailure) -> None:
    """
    Log a failed sign-in.

    :param email: The email address that was typed, which is logged only as its :func:`login_identity`.
    :param failure: Why the sign-in failed.
    """
    logger.warning(
        "sign-in failed: reason=%s identity=%s",
        failure,
        login_identity(email),
    )


__all__ = [
    "LOGIN_IDENTITY_LENGTH",
    "LOGIN_IDENTITY_SALT",
    "LoginFailure",
    "log_login_failure",
    "login_identity",
    "password_failure",
]
