"""
Secure links that the platform emails to a user: creating one, and finding the user when the link is followed.

A user who can't sign in yet, or has forgotten their password, must still prove who they are. The platform does this by
emailing a link that only the owner of the address can receive. Password reset
(:mod:`smarter.apps.core.account.auth.password_reset`) and account activation
(:mod:`smarter.apps.core.account.auth.activation`) both use this module.

**How it works**

A link has the form ``/<path>/<uidb64>/<token>/``, where ``uidb64`` is the user's encoded id. :func:`email_link` creates
it, and :func:`user_from_email_link` checks it and returns the user. :func:`render_email` renders the email that
contains it.

**Rules**

- A link is valid for one day. See :class:`~smarter.lib.django.token_generators.ExpiringTokenGenerator`.
- The token is computed from the user's password and last sign-in, among other things, so a link stops working as soon
  as the user signs in or changes their password.
- The token doesn't record what the link is for. The url's path alone determines whether it resets a password or
  activates an account.
"""

from http import HTTPStatus

from django.http import HttpRequest, HttpResponse
from django.utils.translation import gettext as _

from smarter.apps.core.account.models import User
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.token_generators import (
    ExpiringTokenGenerator,
    SmarterTokenConversionError,
    SmarterTokenExpiredError,
    SmarterTokenIntegrityError,
    SmarterTokenParseError,
)
from smarter.lib.django.views import SmarterView

expiring_token = ExpiringTokenGenerator()


class EmailLinkError(Exception):
    """
    Raised when an emailed link can't be used, because it is malformed, used or expired, or its user doesn't exist.

    :func:`user_from_email_link` raises it for every kind of failure, so that the account api has one exception to
    catch. The api returns the message to the user, with :attr:`status` as the response's HTTP status:

    - **404**: the user doesn't exist, e.g. because it was deleted.
    - **403**: the link has expired. The user can request another.
    - **400**: the link is malformed, or was already used.

    :param message: The reason, in the user's language.
    :param status: The HTTP status of the response.
    """

    def __init__(self, message: str, status: HTTPStatus):
        super().__init__(message)
        self.status = status


def email_link(request: HttpRequest, user: User, url_name: str) -> str:
    """
    Return the absolute url of a new link for a user.

    :param request: The request, for the link's host and protocol.
    :param user: The user.
    :param url_name: The name of the link's url pattern, whose arguments must be ``uidb64`` and ``token``.
    :returns: The link.
    :raises SmarterValueError: If ``user`` is not a User.
    """
    if not isinstance(user, User):
        raise SmarterValueError("Invalid user object.")
    return expiring_token.encode_link(request=request, user=user, reverse_link=url_name)  # type: ignore[arg-type]


def user_from_email_link(uidb64: str, token: str) -> User:
    """
    Return the user to whom an emailed link belongs, if the link is valid and hasn't expired.

    :param uidb64: The link's encoded user id.
    :param token: The link's token.
    :returns: The user.
    :raises EmailLinkError: If the user is unknown, or the link is malformed, used or expired.
    """
    try:
        return expiring_token.decode_link(uidb64=uidb64, token=token)
    except User.DoesNotExist as e:
        raise EmailLinkError(_("Invalid link. The user does not exist."), HTTPStatus.NOT_FOUND) from e
    except SmarterTokenExpiredError as e:
        raise EmailLinkError(str(e), HTTPStatus.FORBIDDEN) from e
    except (
        TypeError,
        ValueError,
        OverflowError,
        SmarterTokenParseError,
        SmarterTokenConversionError,
        SmarterTokenIntegrityError,
    ) as e:
        raise EmailLinkError(str(e), HTTPStatus.BAD_REQUEST) from e


def render_email(request: HttpRequest, template_path: str, context: dict[str, dict[str, str]]) -> str:
    """
    Return the HTML of an email, rendered from its template, minified and without comments.

    :param request: The request, for the template's context processors, e.g. the branding.
    :param template_path: The path of the email's template.
    :param context: The template's context, e.g. the link.
    :returns: The HTML.
    :raises RuntimeError: If the template can't be rendered.
    """
    body = SmarterView().render_clean_html(request, template_path=template_path, context=context)
    if isinstance(body, HttpResponse):
        # render_clean_html() logged why the template failed.
        raise RuntimeError(f"could not render {template_path}.")
    return body
