"""
Password reset: the emailed link with which a user who has forgotten their password chooses a new one.

**How it works**

1. The user enters their email address on the console's sign-in pages, and :func:`send_password_reset_email` emails them
   a link.
2. The user follows the link, ``/password-reset-link/<uidb64>/<token>/``, whose page the console serves.
3. The console's account api, :mod:`smarter.apps.core.account.api.web.views`, calls :func:`user_from_reset_link` to
   check the link, and saves the new password.

The link is valid for one day, and stops working once the password is changed or the user signs in: see
:mod:`smarter.apps.core.account.auth.email_links`. The path must not change, because emails that were already sent
contain it.
"""

from django.http import HttpRequest
from django.utils.translation import gettext as _

from smarter.apps.core.account.models import User
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .email_links import (
    email_link,
    render_email,
    user_from_email_link,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

PASSWORD_RESET_LINK_NAME = "password_reset_link"
"""The name of the link's url, ``/password-reset-link/<uidb64>/<token>/``, in :mod:`smarter.urls.console`."""

EMAIL_TEMPLATE_PATH = "account/authentication/email/password-reset.html"
"""The path of the Django template from which the password reset email is rendered."""


def password_reset_link(request: HttpRequest, user: User) -> str:
    """
    Return the absolute url of a new password reset link for a user.

    :param request: The request, for the link's host and protocol.
    :param user: The user.
    :returns: The link.
    :raises SmarterValueError: If ``user`` is not a User.
    """
    return email_link(request, user, PASSWORD_RESET_LINK_NAME)


def send_password_reset_email(request: HttpRequest, email: str) -> bool:
    """
    Email a password reset link to the user who has an address, if there is one.

    The caller must respond in the same way whatever this function returns, so that the response doesn't reveal which
    addresses have accounts.

    :param request: The request, for the link's host and the email's template context.
    :param email: The email address.
    :returns: True if an email was sent, or False if no user has the address.
    :raises RuntimeError: If the email's template can't be rendered.
    """
    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        logger.debug("no user has the address.")
        return False
    context = {"password_reset": {"url": password_reset_link(request, user)}}
    body = render_email(request, EMAIL_TEMPLATE_PATH, context)
    # the reset link is a secret, so the admin gets no blind copy.
    infrastructure.email.send_email(subject=_("Reset your password"), body=body, to=email, html=True, bcc_admin=False)
    return True


def user_from_reset_link(uidb64: str, token: str) -> User:
    """
    Return the user to whom a password reset link belongs, if the link is valid and hasn't expired.

    :param uidb64: The link's encoded user id.
    :param token: The link's token.
    :returns: The user.
    :raises EmailLinkError: If the user is unknown, or the link is malformed, used or expired.
    """
    return user_from_email_link(uidb64, token)
