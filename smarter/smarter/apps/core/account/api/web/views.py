"""
The web console's sign-in api: signing in and out, signing up, activating an account and resetting a password.

These endpoints, under ``/api/web/account/``, are what the console's sign-in pages call. They replace the forms of the
pages that Django used to render, as JSON for the single-page console (ADR-035). A visitor who isn't signed in must be
able to call them, so they are the only views of the account app's web api that need no session.

**What it provides**

- :class:`SignInApiView` and :class:`SignOutApiView`: start and end a session.
- :class:`SignUpApiView`: create an inactive user, and email them an activation link.
- :class:`ActivateApiView` and :class:`ActivationResendApiView`: activate the user of such a link, and email a new
  one.
- :class:`PasswordResetRequestApiView` and :class:`PasswordResetApiView`: email a password reset link, and set the new
  password of its user.

The other modules of :mod:`smarter.apps.core.account.api.web` use :func:`errors_response` for their own error
responses.

**How it works**

For example, a new user signs up:

1. The console posts the email address and password to ``register/``. :class:`SignUpApiView` validates them, creates
   an inactive user, and emails a link, ``/account/activate/<uidb64>/<token>/``.
2. The user follows the link, which opens a page of the console. The page posts the link's two parts to
   ``activate/<uidb64>/<token>/``.
3. :class:`ActivateApiView` activates the user and signs them in. The response is the console's new session, a
   :class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`, so the console needs no further request.

The bodies and the other responses are the models of :mod:`smarter.apps.core.account.api.web.contract`.

**Security**

- Every POST request needs the CSRF token, which ``GET /api/web/session/`` sets.
- Signing in, signing up, and requesting an activation or a password reset link share one rate limit per IP address,
  :class:`~smarter.lib.django.throttling.SmarterCredentialsRateThrottle`.
- Signing in, and requesting a link, give the same answer for an unknown email address as for a known one, so they
  don't reveal which addresses have accounts. Signing up does reveal it, because an address can belong to only one
  user.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional, TypeVar

from django.contrib.auth import logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.http import HttpRequest, JsonResponse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from pydantic import ValidationError

from smarter.apps.core.account.auth.activation import activate, resend_activation_email
from smarter.apps.core.account.auth.email_links import EmailLinkError
from smarter.apps.core.account.auth.multitenant import inactive_subscription_message
from smarter.apps.core.account.auth.password_reset import (
    send_password_reset_email,
    user_from_reset_link,
)
from smarter.apps.core.account.auth.sign_in import (
    awaits_activation,
    email_is_taken,
    has_inactive_subscription,
    sign_in_with_email,
    sign_up,
)
from smarter.apps.core.account.models import User
from smarter.apps.core.platform import services
from smarter.apps.core.platform.console.contract import ConsoleSessionModel
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.throttling import credentials_throttle_wait
from smarter.lib.django.views import SmarterView

from .contract import (
    AccountErrors,
    AccountMessage,
    ActivationResendRequest,
    NewPasswordRequest,
    PasswordResetRequest,
    SignInRequest,
    SignUpRequest,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING, waffle.SmarterWaffleSwitches.VIEW_LOGGING]
)

RequestModel = TypeVar("RequestModel", bound=ConsoleSessionModel)


class InvalidRequestError(Exception):
    """
    The body of a request isn't JSON, or doesn't match the endpoint's model.

    :meth:`AccountApiView.read_body` raises it. Each view catches it, and answers ``400`` with a general message. The
    exception's own message may quote the body, which may contain a password, so it is neither returned nor logged.
    """


def errors_response(
    detail: str,
    field_errors: Optional[dict[str, list[str]]] = None,
    status: HTTPStatus = HTTPStatus.BAD_REQUEST,
) -> JsonResponse:
    """
    Return the response to a request that was refused.

    :param detail: The reason, for the form as a whole, in the user's language.
    :param field_errors: The messages of each refused field, by the field's camelCase name, or None if no field is to
        blame.
    :param status: The HTTP status.
    :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountErrors`, as JSON.
    """
    errors = AccountErrors(detail=detail, field_errors=field_errors or {})
    return JsonResponse(errors.to_json(), status=status)


def message_response(detail: str) -> JsonResponse:
    """
    Return the response to a request that succeeded, with a message for the user.

    :param detail: The message, in the user's language.
    :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountMessage`, as JSON.
    """
    return JsonResponse(AccountMessage(detail=detail).to_json(), status=HTTPStatus.OK)


def session_response(request: HttpRequest) -> JsonResponse:
    """
    Return the console's session, after the user signed in or out.

    :param request: The request, whose session changed.
    :returns: The new :class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`, as JSON.
    """
    # the API app builds the console's session: see smarter.apps.core.platform.services.
    session = services.console_session(request)
    return JsonResponse(session.to_json(), status=HTTPStatus.OK)


def unknown_error_response() -> JsonResponse:
    """
    Return the response to a request that failed on the server, such as one whose email could not be rendered.

    :returns: A ``500`` response, with a general message for the user.
    """
    return errors_response(
        _("An unknown error occurred. Please try again later."),
        status=HTTPStatus.INTERNAL_SERVER_ERROR,
    )


def link_error_response(error: EmailLinkError) -> JsonResponse:
    """
    Return the response for an emailed link that can't be used.

    :param error: The error, whose message is the reason and whose ``status`` is the HTTP status.
    :returns: A ``404`` response for an unknown user, ``403`` for an expired link, or ``400`` for a malformed or used
        one.
    """
    return errors_response(str(error), status=error.status)


def throttled_response(wait: int) -> JsonResponse:
    """
    Return the response to a request that exceeds the credentials rate limit.

    :param wait: The number of seconds to wait before retrying.
    :returns: A ``429`` response, whose ``Retry-After`` header is ``wait``.
    """
    response = errors_response(
        _("Too many attempts. Try again in a minute."),
        status=HTTPStatus.TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(wait)
    return response


def email_errors(email: str) -> list[str]:
    """
    Validate the format of an email address.

    :param email: The email address.
    :returns: Django's messages, in the user's language. Empty if the address is valid.
    """
    try:
        validate_email(email)
    except DjangoValidationError as e:
        return list(e.messages)
    return []


def password_errors(password: str, user: User) -> list[str]:
    """
    Validate a password with Django's password validators.

    :param password: The password.
    :param user: The user whose password it is, so that one that resembles their email address is refused.
    :returns: The validators' messages, in the user's language. Empty if the password is accepted.
    """
    try:
        validate_password(password, user=user)
    except DjangoValidationError as e:
        return list(e.messages)
    return []


@method_decorator(never_cache, name="dispatch")
class AccountApiView(SmarterView):
    """
    The base class of the sign-in api's views, which parses JSON bodies and applies the credentials rate limit.

    Unlike the other views of the account app's web api, it doesn't require a signed-in user. Its responses are never
    cached. A view accepts only ``POST``, unless it sets ``http_method_names``.

    A subclass whose request contains a password, or causes an email to be sent, starts by calling
    :meth:`throttle_credentials`, and returns its response if there is one. It then parses the body with
    :meth:`read_body`.
    """

    http_method_names = ["post"]

    def read_body(self, request: HttpRequest, model: type[RequestModel]) -> RequestModel:
        """
        Parse the request's JSON body into the endpoint's model.

        :param request: The request.
        :param model: The endpoint's request model.
        :returns: The body, as an instance of ``model``.
        :raises InvalidRequestError: If the body isn't JSON, or doesn't match the model.
        """
        try:
            data = json.loads(request.body or b"{}")
            return model.model_validate(data)
        except (ValueError, ValidationError) as e:
            raise InvalidRequestError(str(e)) from e

    def throttle_credentials(self, request: HttpRequest) -> Optional[JsonResponse]:
        """
        Count the request against the credentials rate limit of its IP address.

        :param request: The request.
        :returns: A ``429`` response if the address has made too many attempts; otherwise None.
        """
        wait = credentials_throttle_wait(request, self)
        if wait is None:
            return None
        return throttled_response(wait)


class SignInApiView(AccountApiView):
    """
    Sign in with an email address and a password: ``POST /api/web/account/login/``.

    The response to a successful request is the console's new session. An unknown address and a wrong password both
    get the same ``400`` response, so that it doesn't reveal which addresses have accounts. Only someone who enters
    the right password learns that an account hasn't been activated yet, or that its subscription is inactive (``403``).
    The console then links to the inactive account page. The credentials rate limit applies.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Sign the user in, and return the new session.

        :param request: The request, whose body is a
            :class:`~smarter.apps.core.account.api.web.contract.SignInRequest`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The new :class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`; ``400``, with an
            :class:`~smarter.apps.core.account.api.web.contract.AccountErrors`, for an invalid body or credentials
            that don't match; ``403`` for the right password of an account that isn't activated yet, or whose
            subscription is inactive; or ``429``.
        """
        throttled = self.throttle_credentials(request)
        if throttled is not None:
            return throttled
        try:
            body = self.read_body(request, SignInRequest)
        except InvalidRequestError:
            return errors_response(_("The request is invalid."))
        user = sign_in_with_email(request, body.email, body.password)
        if user is not None:
            return session_response(request)
        if awaits_activation(body.email, body.password):
            # only someone who knows the password learns that the account is waiting.
            return errors_response(
                _("Your account isn't activated yet. Follow the link that we emailed you, or ask for a new one."),
                status=HTTPStatus.FORBIDDEN,
            )
        if has_inactive_subscription(body.email, body.password):
            return errors_response(inactive_subscription_message(), status=HTTPStatus.FORBIDDEN)
        return errors_response(_("Email and/or password do not match."))


class SignOutApiView(AccountApiView):
    """
    Sign out: ``POST /api/web/account/logout/``.

    It ends the browser's Django session. The response is the session of an anonymous visitor, with which the console
    shows its sign-in page. The request needs no body, and succeeds even if nobody is signed in.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Sign the user out, and return an anonymous visitor's session.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The new :class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`.
        """
        logout(request)
        return session_response(request)


class SignUpApiView(AccountApiView):
    """
    Sign up: ``POST /api/web/account/register/`` creates an inactive user, and emails them an activation link.

    The user can sign in only after following the link, which proves that the email address is theirs: see
    :class:`ActivateApiView`. An operator turns self-service registration on with the ``ENABLE_ACCOUNT_REGISTRATION``
    switch. While the switch is off, the view answers ``404``. The credentials rate limit applies.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Create the user, and email them a link that activates their account.

        :param request: The request, whose body is a
            :class:`~smarter.apps.core.account.api.web.contract.SignUpRequest`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountMessage`; ``400``, with the errors of
            the email address and the password; ``404`` while registration is closed; ``429``; or ``500`` if the email
            can't be rendered, in which case the inactive user exists, and can request a new link.
        """
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_ACCOUNT_REGISTRATION):
            return errors_response(_("Registration is closed."), status=HTTPStatus.NOT_FOUND)
        throttled = self.throttle_credentials(request)
        if throttled is not None:
            return throttled
        try:
            body = self.read_body(request, SignUpRequest)
        except InvalidRequestError:
            return errors_response(_("The request is invalid."))

        field_errors = self._field_errors(body)
        if field_errors:
            return errors_response(_("Please correct the errors below."), field_errors)

        try:
            sign_up(request, body.email, body.password)
        except RuntimeError:
            # the user exists, inactive, and can ask for a new link once the template is fixed.
            logger.error("could not render the activation email.")
            return unknown_error_response()
        return message_response(_("We have emailed you a link to activate your account. Follow it to sign in."))

    def _field_errors(self, body: SignUpRequest) -> dict[str, list[str]]:
        """
        Validate the email address and password of a sign-up request.

        :param body: The request's body.
        :returns: The messages of each invalid field, by field name (``email``, ``password``). Empty if both are
            valid.
        """
        field_errors: dict[str, list[str]] = {}
        invalid_email = email_errors(body.email)
        if invalid_email:
            field_errors["email"] = invalid_email
        elif email_is_taken(body.email):
            field_errors["email"] = [_("An account with this email address already exists. Please sign in.")]
        # the password is checked against the would-be user, so that one like their address is refused.
        candidate = User(username=body.email, email=body.email)
        invalid_password = password_errors(body.password, candidate)
        if invalid_password:
            field_errors["password"] = invalid_password
        return field_errors


class ActivateApiView(AccountApiView):
    """
    Activate an account with its emailed link: ``POST /api/web/account/activate/<uidb64>/<token>/``.

    The emailed link, ``/account/activate/<uidb64>/<token>/``, opens a page of the console, which calls this endpoint
    with the link's two parts. The user is signed in as well, which makes the link's token invalid, so the link works
    only once.

    The credentials rate limit doesn't apply, because the token is itself the credential. The same is true of
    :class:`PasswordResetApiView`.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Activate the link's user, sign them in, and return the new session.

        :param request: The request, which needs no body.
        :param args: Unused.
        :param kwargs: The ``uidb64`` and ``token`` of the link.
        :returns: The new :class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`; or ``404``,
            ``403`` or ``400`` for a link that can't be used: see :func:`link_error_response`.
        """
        try:
            activate(request, kwargs["uidb64"], kwargs["token"])
        except EmailLinkError as e:
            return link_error_response(e)
        return session_response(request)


class ActivationResendApiView(AccountApiView):
    """
    Email a new activation link: ``POST /api/web/account/activation-resend/``.

    It is for a user who signed up, and lost the email or let its link expire. Only an inactive user who signed up
    with a password can activate by email. One whom social sign-in created, or whom an administrator deactivated,
    must wait for an administrator. The response is the same whether or not an email was sent, so that it doesn't
    reveal which addresses have accounts. The credentials rate limit applies.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Email a new link to the user who has the address, if they may activate their account by email.

        :param request: The request, whose body is an
            :class:`~smarter.apps.core.account.api.web.contract.ActivationResendRequest`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountMessage`, the same whether or not an
            email was sent; ``400`` for an invalid address; ``429``; or ``500`` if the email can't be rendered.
        """
        throttled = self.throttle_credentials(request)
        if throttled is not None:
            return throttled
        try:
            body = self.read_body(request, ActivationResendRequest)
        except InvalidRequestError:
            return errors_response(_("The request is invalid."))
        invalid_email = email_errors(body.email)
        if invalid_email:
            return errors_response(_("Please correct the errors below."), {"email": invalid_email})
        try:
            resend_activation_email(request, body.email)
        except RuntimeError:
            logger.error("could not render the email.")
            return unknown_error_response()
        # the same answer whether or not the address has an inactive account, so that it isn't revealed.
        return message_response(
            _("If an account with this email address is waiting to be activated, we have sent it a new link.")
        )


class PasswordResetRequestApiView(AccountApiView):
    """
    Email a password reset link: ``POST /api/web/account/password-reset-request/``.

    It is for a user who has forgotten their password, and is the first of two steps: :class:`PasswordResetApiView`
    sets the new password. The response is the same whether or not a user has the address, so that it doesn't reveal
    which addresses have accounts. The credentials rate limit applies.
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Email a password reset link to the user who has the address, if there is one.

        :param request: The request, whose body is a
            :class:`~smarter.apps.core.account.api.web.contract.PasswordResetRequest`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountMessage`, the same whether or not an
            email was sent; ``400`` for an invalid address; ``429``; or ``500`` if the email can't be rendered.
        """
        throttled = self.throttle_credentials(request)
        if throttled is not None:
            return throttled
        try:
            body = self.read_body(request, PasswordResetRequest)
        except InvalidRequestError:
            return errors_response(_("The request is invalid."))
        invalid_email = email_errors(body.email)
        if invalid_email:
            return errors_response(_("Please correct the errors below."), {"email": invalid_email})
        try:
            send_password_reset_email(request, body.email)
        except RuntimeError:
            logger.error("could not render the email.")
            return unknown_error_response()
        # the same answer whether or not a user has the address, so that it isn't revealed.
        return message_response(
            _("If an account has this email address, we have sent it a link to reset the password.")
        )


class PasswordResetApiView(AccountApiView):
    """
    Check a password reset link, and set the new password: ``/api/web/account/password-reset/<uidb64>/<token>/``.

    The emailed link, ``/password-reset-link/<uidb64>/<token>/``, opens a page of the console, which calls this
    endpoint with the link's two parts. ``GET`` checks the link before the page asks for a password, and ``POST`` sets
    the password. The new password makes the link's token invalid, so the link works only once. The user isn't signed
    in, and must do so with the new password.
    """

    http_method_names = ["get", "post"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Check that the link can be used.

        Nothing is changed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The ``uidb64`` and ``token`` of the link.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountMessage`; or ``404``, ``403`` or
            ``400`` for a link that can't be used: see :func:`link_error_response`.
        """
        try:
            user_from_reset_link(kwargs["uidb64"], kwargs["token"])
        except EmailLinkError as e:
            return link_error_response(e)
        return message_response(_("Choose a new password."))

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Set the new password of the link's user.

        :param request: The request, whose body is a
            :class:`~smarter.apps.core.account.api.web.contract.NewPasswordRequest`.
        :param args: Unused.
        :param kwargs: The ``uidb64`` and ``token`` of the link.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountMessage`; ``400`` if the two passwords
            differ or Django's validators refuse the password; or ``404``, ``403`` or ``400`` for a link that can't be
            used.
        """
        try:
            user = user_from_reset_link(kwargs["uidb64"], kwargs["token"])
        except EmailLinkError as e:
            return link_error_response(e)
        try:
            body = self.read_body(request, NewPasswordRequest)
        except InvalidRequestError:
            return errors_response(_("The request is invalid."))
        if body.password != body.password_confirm:
            return errors_response(
                _("Please correct the errors below."),
                {"passwordConfirm": [_("Passwords do not match.")]},
            )
        invalid_password = password_errors(body.password, user)
        if invalid_password:
            return errors_response(_("Please correct the errors below."), {"password": invalid_password})
        user.set_password(body.password)
        user.save()
        logger.info("reset the password of user %s", user.pk)
        return message_response(_("Your password has been changed. Sign in with it."))
