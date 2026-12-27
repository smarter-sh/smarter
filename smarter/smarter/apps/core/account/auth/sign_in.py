"""
Sign-in and sign-up with an email address and a password.

The console's account api, :mod:`smarter.apps.core.account.api.web.views`, validates the submitted forms and calls these
functions.

- :func:`sign_in_with_email` signs a user in, and logs a failure with its reason
  (:mod:`smarter.apps.core.account.auth.login_audit`).
- :func:`awaits_activation` detects a user who has the correct password but hasn't followed the activation link yet, so
  that the console can offer to send another.
- :func:`has_inactive_subscription` detects a user of a hosted platform who has the correct password but no active
  subscription.
- :func:`email_is_taken` and :func:`sign_up` register a new user, who is inactive until they activate the account
  (:mod:`smarter.apps.core.account.auth.activation`).

Signing in must not reveal which email addresses have accounts, so the api responds to a wrong address and a wrong
password with the same message. Signing up is the exception: the form reports an address that is already in use.
"""

from typing import Optional

from django.contrib.auth import authenticate, login
from django.http import HttpRequest

from smarter.apps.core.account.models import User
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active

from .activation import (
    can_activate_by_email,
    send_activation_email,
)
from .login_audit import (
    LoginFailure,
    log_login_failure,
    login_identity,
    password_failure,
)
from .multitenant import email_or_none, verify_payment_status

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.VIEW_LOGGING]
)


def sign_in_with_email(request: HttpRequest, email: str, password: str) -> Optional[User]:
    """
    Sign in the user who has an email address and password, in the request's session.

    A failure is logged with its reason: an unknown address, or the result of
    :func:`~smarter.apps.core.account.auth.login_audit.password_failure`. The caller must respond to every failure in
    the same way, so that the response doesn't reveal which addresses have accounts.

    :param request: The request, in whose session the user is signed in.
    :param email: The email address, which belongs to only one user.
    :param password: The password.
    :returns: The signed-in user, or None.
    """
    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        log_login_failure(email, LoginFailure.UNKNOWN_ACCOUNT)
        return None
    authenticated_user = authenticate(request, username=user.username, password=password)
    if authenticated_user is None:
        failure = password_failure(user)
        if has_inactive_subscription(email, password):
            failure = LoginFailure.INACTIVE_SUBSCRIPTION
        log_login_failure(email, failure)
        return None
    login(request, authenticated_user)
    logger.debug("signed in identity %s", login_identity(email))
    return authenticated_user  # type: ignore[return-value]


def email_is_taken(email: str) -> bool:
    """
    Return whether a user already has an email address, regardless of its case.

    :param email: The email address.
    :returns: True if a user has the address.
    """
    return User.objects.filter(email__iexact=email).exists()


def awaits_activation(email: str, password: str) -> bool:
    """
    Return whether an email address and password belong to a user who hasn't activated their account yet.

    The result is True only if the password is correct, so the caller may tell the user about it without revealing which
    addresses have accounts.

    :param email: The email address, whose case is ignored.
    :param password: The password.
    :returns: True for an inactive user who may activate by email and who has this password.
    """
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        return False
    if not can_activate_by_email(user):
        return False
    return user.check_password(password)


def has_inactive_subscription(email: str, password: str) -> bool:
    """
    Return whether a user can't sign in only because their subscription to a hosted platform is inactive.

    The result is True only if the password is correct, so the caller may tell the user about it without revealing which
    addresses have accounts. On a platform without multitenant authentication, the result is always False.

    :param email: The email address, whose case is ignored.
    :param password: The password.
    :returns: True for an active user who has this password, and whose subscription is inactive. See
        :func:`~smarter.apps.core.account.auth.multitenant.verify_payment_status`.
    """
    if not switch_is_active(SmarterWaffleSwitches.ENABLE_MULTITENANT_AUTHENTICATION):
        return False
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        return False
    if not user.is_active:
        return False
    if not user.check_password(password):
        return False
    subscription_is_active = verify_payment_status(user.get_username(), email_or_none(user.email))
    return not subscription_is_active


def sign_up(request: HttpRequest, email: str, password: str) -> User:
    """
    Create an inactive user whose username is their email address, and email them an activation link.

    The user can sign in once they have followed the link: see :mod:`smarter.apps.core.account.auth.activation`. The
    caller must first check that no other user has the address, and that the password is acceptable.

    :param request: The request, for the link's host and the email's template context.
    :param email: The email address, which is also the username.
    :param password: The password.
    :returns: The new, inactive user.
    :raises RuntimeError: If the email's template can't be rendered.
    """
    user = User.objects.create_user(email, password=password, email=email, is_active=False)
    logger.info("created identity %s", login_identity(email))
    send_activation_email(request, user)
    return user
