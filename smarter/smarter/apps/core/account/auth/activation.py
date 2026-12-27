"""
Account activation: the emailed link with which a new user proves that an email address is theirs.

A user who signs up with an email address and a password is inactive, and can't sign in, until they follow the link that
the platform emails to them. Without this step, a person could register with somebody else's address.

**How it works**

1. :func:`~smarter.apps.core.account.auth.sign_in.sign_up` creates the inactive user and calls
   :func:`send_activation_email`.
2. The user follows the link, ``/account/activate/<uidb64>/<token>/``. The console serves its page, which calls the
   account api (:mod:`smarter.apps.core.account.api.web.views`).
3. The api calls :func:`activate`, which activates the user and signs them in. Signing in invalidates the link, so it
   can't be used twice.

If the link has expired, :func:`resend_activation_email` sends another. See
:mod:`smarter.apps.core.account.auth.email_links` for how long a link is valid.

**Rules**

- Only users who signed up with a password receive an activation email. Users created by social sign-in are inactive
  too, but an administrator activates them.
- A user whom an administrator deactivated can't activate themselves, by any link. See :func:`can_activate_by_email`.
- New users can register only while the ``ENABLE_ACCOUNT_REGISTRATION`` waffle switch is active.
"""

from http import HTTPStatus

from django.contrib.auth import login
from django.http import HttpRequest
from django.utils.translation import gettext as _

from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .email_links import (
    EmailLinkError,
    email_link,
    render_email,
    user_from_email_link,
)
from .login_audit import login_identity

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

ACCOUNT_ACTIVATE_LINK_NAME = "account:account_activate"
"""The name of the link's url, ``/account/activate/<uidb64>/<token>/``, in :mod:`smarter.apps.core.account.urls`."""

EMAIL_TEMPLATE_PATH = "account/authentication/email/account-activation.html"
"""The path of the Django template from which the activation email is rendered."""

PASSWORD_BACKEND = "django.contrib.auth.backends.ModelBackend"
"""
The authentication backend that :func:`activate` records in the session of the user it signs in.

It is Django's password backend, because every user who activates by email signed up with a password.
"""


def can_activate_by_email(user: User) -> bool:
    """
    Return whether a user signed up, and is still waiting to activate their account with an emailed link.

    An inactive user is either new, or was deactivated by an administrator, and ``is_active`` is False for both. Only a
    new user may activate themselves. Two facts identify one:

    - They have never signed in. Activating an account signs the user in, which sets ``last_login``.
    - They have no :class:`~smarter.apps.core.account.models.UserProfile`. Someone who signs up receives it when they
      first sign in, but a user whom an administrator adds has one from the start. ``last_login`` alone isn't enough,
      because a user who only calls the api with a key never signs in.

    Someone who signs up, and whom an administrator adds to an account before they follow the link, must therefore be
    activated by an administrator.

    :param user: The user.
    :returns: True for an inactive user who signed up with a password and has never been active. A user created by
        social sign-in has no usable password, and must wait for an administrator.
    """
    if user.is_active:
        return False
    if user.last_login is not None:
        return False
    if not user.has_usable_password():
        return False
    has_profile = UserProfile.objects.filter(user_id=user.pk).exists()
    return not has_profile


def activation_link(request: HttpRequest, user: User) -> str:
    """
    Return the absolute url of a new activation link for a user.

    :param request: The request, for the link's host and protocol.
    :param user: The user.
    :returns: The link.
    """
    return email_link(request, user, ACCOUNT_ACTIVATE_LINK_NAME)


def send_activation_email(request: HttpRequest, user: User) -> None:
    """
    Email a user a link that activates their account.

    :param request: The request, for the link's host and the email's template context.
    :param user: The inactive user.
    :raises RuntimeError: If the email's template can't be rendered.
    """
    context = {"account_activation": {"url": activation_link(request, user)}}
    body = render_email(request, EMAIL_TEMPLATE_PATH, context)
    # the activation link is a secret, so the admin gets no blind copy.
    infrastructure.email.send_email(
        subject=_("Activate your account."), body=body, to=user.email, html=True, bcc_admin=False
    )
    logger.info("sent to identity %s", login_identity(user.email))


def resend_activation_email(request: HttpRequest, email: str) -> bool:
    """
    Email a new activation link to the user who has an address, if that user may activate by email.

    The caller must respond in the same way whatever this function returns, so that the response doesn't reveal which
    addresses have accounts.

    :param request: The request.
    :param email: The email address, whose case is ignored.
    :returns: True if an email was sent.
    :raises RuntimeError: If the email's template can't be rendered.
    """
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        return False
    if not can_activate_by_email(user):
        return False
    send_activation_email(request, user)
    return True


def activate(request: HttpRequest, uidb64: str, token: str) -> User:
    """
    Activate the user to whom an activation link belongs, and sign them in.

    Signing in changes the user's last sign-in, from which the link's token is computed, so the link can't be used
    again.

    :param request: The request, in whose session the user is signed in.
    :param uidb64: The link's encoded user id.
    :param token: The link's token.
    :returns: The active, signed-in user.
    :raises EmailLinkError: If the user is unknown, or the link is malformed, used or expired; or, with the status 403,
        if an administrator deactivated the user, who therefore can't activate themselves.
    """
    user = user_from_email_link(uidb64, token)
    if not user.is_active:
        # a password reset link's token is valid here too, and is also sent to users whom an administrator deactivated.
        if not can_activate_by_email(user):
            logger.warning("refused to activate identity %s, who was deactivated", login_identity(user.email))
            raise EmailLinkError(_("This user is inactive."), HTTPStatus.FORBIDDEN)
        user.is_active = True
        user.save(update_fields=["is_active"])
        logger.info("activated identity %s", login_identity(user.email))
    login(request, user, backend=PASSWORD_BACKEND)
    return user
