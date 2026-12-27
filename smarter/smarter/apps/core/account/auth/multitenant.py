"""
Authentication backends of a hosted Smarter platform, which admit only users whose subscription is active.

On a self-hosted platform, Django's own backends are sufficient. A hosted platform is sold by subscription, so its
settings use the backends of this module instead, in ``DJANGO_AUTHENTICATION_BACKENDS``. Each one signs the user in as
usual, and then checks their subscription.

- :class:`DjangoModelBackendMultitenant`: a username and password.
- :class:`GoogleOAuth2Multitenant` and :class:`GithubOAuth2Multitenant`: Google and GitHub.

A user whose subscription is inactive isn't signed in. With a password, the sign-in api responds with the reason
(:func:`~smarter.apps.core.account.auth.sign_in.has_inactive_subscription`), and the sign-in page links to
``/account/inactive/``. With Google or GitHub, the backend raises :class:`InactiveSubscriptionError`, for which
:class:`~smarter.apps.core.account.auth.pipeline.SmarterSocialAuthExceptionMiddleware` redirects to the same page.

**How it works**

:func:`verify_payment_status` sends a request to the Account Manager (https://github.com/smarter-sh/account-manager),
the service that manages subscriptions::

    GET https://api.am.smarter.sh/accounts/subscription-status/

    Authorization: Platform <the platform key>
    X-Client-Domain: platform.smarter.sh
    X-Client-Username: <username>
    X-Client-Email: <email>

The response is HTTP 200 if the subscription is active, and a 4xx status otherwise. The username and email address
identify the user together, so that another person with the same username can't be mistaken for them. The platform key,
``smarter_settings.account_manager_api_key``, identifies the platform, and the Account Manager issues one per platform.
If no key is set, the request is sent without one, and the Account Manager answers it only until it requires keys.

**Rules**

- Subscriptions are checked only while the ``ENABLE_MULTITENANT_AUTHENTICATION`` waffle switch is active. Superusers are
  never checked.
- If the Account Manager can't be reached or fails, the user is admitted, so that its outage doesn't lock out paying
  users.
- Only an answer from the Account Manager is cached (:func:`subscription_status_code`), never a failure.
"""

from http import HTTPStatus
from typing import Optional

import requests
from cache_results import cache_results
from django.contrib import messages
from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext as _
from requests.exceptions import RequestException, Timeout
from social_core.backends.github import GithubOAuth2
from social_core.backends.google import GoogleOAuth2
from social_core.exceptions import AuthException

from smarter.apps.core.account.models import User
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active

logger = logging.getSmarterLogger(__name__)

USERNAME = "username"
SUBSCRIPTION_STATUS_API_URL = f"https://api.am.{smarter_settings.platform_root_domain}/accounts/subscription-status/"
"""
The url of the Account Manager's endpoint that returns the status of a user's subscription.

See https://github.com/smarter-sh/account-manager.
"""


ACCOUNT_MANAGER_AUTH_SCHEME = "Platform"
"""The scheme that precedes the platform key in the ``Authorization`` header of a request to the Account Manager."""


def subscription_status_headers(username: str, email: Optional[str]) -> dict[str, str]:
    """
    Return the headers of a subscription status request, which identify the platform and the user.

    The platform key is read from the settings here, and is never passed as an argument, because the arguments of the
    cached :func:`subscription_status_code` form its cache key and are logged.

    :param username: The user's username.
    :param email: The user's email address, or None.
    :returns: The headers.
    """
    headers = {
        "accept": "application/json",
        "X-Client-Domain": smarter_settings.environment_platform_domain,
        "X-Client-Username": username,
    }
    if email is not None:
        headers["X-Client-Email"] = email
    api_key = smarter_settings.account_manager_api_key
    if api_key is not None:
        headers["Authorization"] = f"{ACCOUNT_MANAGER_AUTH_SCHEME} {api_key.get_secret_value()}"
    return headers


def email_or_none(email: object) -> Optional[str]:
    """
    Return an email address without surrounding spaces, or None if there is no address.

    :param email: The email address of a user, or of the user details that a provider sent. It may be missing.
    :returns: The address, or None.
    """
    if not isinstance(email, str):
        return None
    stripped = email.strip()
    if not stripped:
        return None
    return stripped


def inactive_subscription_message() -> str:
    """
    Return the message for a user who can't sign in because their subscription is inactive.

    :returns: The message, in the language of the request.
    """
    return _("Your subscription is not active. Please check the status of your account.")


class InactiveSubscriptionError(AuthException):
    """
    Raised when a user signs in with Google or GitHub, and their subscription is inactive.

    It stops the social sign-in pipeline at its first step, so no user is created, updated or signed in.
    :class:`~smarter.apps.core.account.auth.pipeline.SmarterSocialAuthExceptionMiddleware` handles it by redirecting to
    the inactive account page.
    """


class SubscriptionStatusUnavailableError(Exception):
    """
    Raised when the Account Manager responds to a subscription status request with a server error (5xx).

    :func:`subscription_status_code` raises it instead of returning the status, for two reasons. An exception isn't
    cached, so the next sign-in sends a new request. It also distinguishes a failure of the Account Manager from the
    answer that the subscription is inactive. :func:`verify_payment_status` catches the exception, logs it and admits
    the user.
    """


@cache_results()
def subscription_status_code(username: str, email: Optional[str] = None) -> int:
    """
    Return the HTTP status that the Account Manager gives for a user's subscription: 200 if it is active.

    The answer is cached. A connection error or a server error raises an exception, so it isn't cached, and the next
    sign-in sends a new request. :func:`verify_payment_status` evaluates the waffle switch and the cheaper checks before
    it calls this function, so that a change to them takes effect immediately.

    :param username: The user's username. It is part of the cache key, so it must be the string, not the User.
    :param email: The user's email address, or None. It is also part of the cache key.
    :returns: The HTTP status code: 200, or a 4xx.
    :raises requests.RequestException: If the endpoint can't be reached.
    :raises SubscriptionStatusUnavailableError: If the endpoint responds with a 5xx status.
    """
    headers = subscription_status_headers(username, email)
    response = requests.get(SUBSCRIPTION_STATUS_API_URL, headers=headers, timeout=5)
    status_code = response.status_code
    logger.info(
        "Subscription status API response for user %s: %s",
        mask_email(username),
        status_code,
    )
    if status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
        raise SubscriptionStatusUnavailableError(f"subscription status api answered {status_code}")
    return status_code


def verify_payment_status(username: str, email: Optional[str] = None) -> bool:
    """
    Return whether a user may sign in according to the status of their subscription.

    The Account Manager is asked only while multitenant authentication is switched on, and never about a superuser. If
    the status can't be determined, the function returns True, so that a temporary failure doesn't lock users out. The
    log messages of the two early returns omit the username, because it is often a person's name.

    :param username: The user's username.
    :param email: The user's email address, or None. The Account Manager requires it from a platform that sends a key.
        Without it, the response is 400, which counts as an inactive subscription.
    :returns: False only if the Account Manager answers that the subscription is not active.
    """
    # check to see if multitenant authentication is enabled
    if not switch_is_active(SmarterWaffleSwitches.ENABLE_MULTITENANT_AUTHENTICATION):
        logger.info(
            "Multitenant authentication is disabled; skipping the payment status check. You can enable multitenant authentication by activating the corresponding waffle switch in the Django admin console.",
        )
        return True

    # Superusers are always allowed access
    is_superuser = User.objects.filter(username=username, is_superuser=True, is_active=True).exists()
    if is_superuser:
        logger.info(
            "the user is a superuser; skipping the payment status check.",
        )
        return True

    try:
        status_code = subscription_status_code(username, email)
    except Timeout as timeout_err:
        log_status_error("Timeout", username, timeout_err)
        return True
    except (RequestException, SubscriptionStatusUnavailableError) as request_err:
        log_status_error(type(request_err).__name__, username, request_err, stack_info=True)
        return True
    # pylint: disable=broad-except
    except Exception as e:
        log_status_error("Unexpected", username, e, stack_info=True)
        return True

    is_active = status_code == HTTPStatus.OK
    return is_active


def log_status_error(err_type: str, username: str, err: Exception, stack_info: bool = False) -> None:
    """
    Log a failed request for a user's subscription status.

    :param err_type: The kind of error, e.g. ``Timeout``.
    :param username: The user whose status was checked.
    :param err: The exception.
    :param stack_info: Whether to log the stack.
    """
    logger.error(
        "%s error occurred while verifying payment status for user %s: %s",
        err_type,
        mask_email(username),
        err,
        stack_info=stack_info,
    )


class PaymentVerifiedUserDetailsMixin:
    """
    Adds a check of the user's subscription to an OAuth2 authentication backend, such as Google's or GitHub's.

    A subclass inherits from this mixin first and from the provider's backend second, as in ``class
    GoogleOAuth2Multitenant(PaymentVerifiedUserDetailsMixin, GoogleOAuth2)``. The mixin's :meth:`get_user_details` then
    replaces the backend's own, calls it through ``super()``, and checks the subscription of the user it returns.

    For a user whose subscription is inactive, it raises :class:`InactiveSubscriptionError`. A subclass can override
    :meth:`allow_unpaid_user` to make exceptions.
    """

    def allow_unpaid_user(self, details: dict) -> bool:
        """
        Return whether a user whose subscription is inactive may still sign in.

        :param details: The user's details from the provider.
        :returns: False. A subclass can override the method.
        """
        return False

    def get_user_details(self, response):
        """
        Return the user's details from the provider, if their subscription is active.

        If the details have no username, the subscription isn't checked.

        :param response: The provider's data about the user.
        :returns: The user's details, or None if the provider's backend returned none.
        :raises InactiveSubscriptionError: If the subscription is inactive, unless :meth:`allow_unpaid_user` makes an
            exception.
        """
        # the backend that this mixin precedes in the MRO, e.g. GoogleOAuth2, defines get_user_details().
        details = super().get_user_details(response)  # type: ignore[misc]
        if details is None:
            # authentication failed, so no point in checking payment status
            return None
        if not isinstance(details, dict):
            # this should never happen, but log just in case
            logger.error(
                "could not verify payment status. Expected user details to be a dictionary, got %s.",
                type(details),
            )
            return details
        username = details.get(USERNAME)
        if not isinstance(username, str) or not username:
            # without a username there is nothing to check; verify_payment_status() fails open, and so does this.
            logger.warning(
                "the user details have no username, so the payment status is not checked.",
            )
            return details
        email = email_or_none(details.get("email"))
        if verify_payment_status(username, email):
            return details
        if self.allow_unpaid_user(details):
            return details
        raise InactiveSubscriptionError(self, inactive_subscription_message())  # type: ignore[arg-type]


class GoogleOAuth2Multitenant(PaymentVerifiedUserDetailsMixin, GoogleOAuth2):
    """
    The authentication backend with which users of a hosted platform sign in with Google.

    It is Google's backend from ``social_core``, extended by :class:`PaymentVerifiedUserDetailsMixin` to check the
    user's subscription. A hosted platform lists it in ``AUTHENTICATION_BACKENDS`` in place of
    ``social_core.backends.google.GoogleOAuth2``. :data:`~smarter.apps.core.account.auth.oauth.GOOGLE_OAUTH_BACKENDS`
    contains both, so the sign-in page offers Google with either.
    """


class GithubOAuth2Multitenant(PaymentVerifiedUserDetailsMixin, GithubOAuth2):
    """
    The authentication backend with which users of a hosted platform sign in with GitHub.

    It is GitHub's backend from ``social_core``, extended by :class:`PaymentVerifiedUserDetailsMixin` to check the
    user's subscription. A hosted platform lists it in ``AUTHENTICATION_BACKENDS`` in place of
    ``social_core.backends.github.GithubOAuth2``.

    In the local environment, a user without an active subscription can still sign in, so that developers can test this
    backend.
    """

    def allow_unpaid_user(self, details: dict) -> bool:
        """
        Return whether a user whose subscription is inactive may still sign in: only in the local environment.

        :param details: The user's details from GitHub.
        :returns: True in the local environment.
        """
        if smarter_settings.environment == SmarterEnvironments.LOCAL:
            logger.warning("the subscription is inactive, which is allowed in the local environment.")
            return True
        return False


class DjangoModelBackendMultitenant(ModelBackend):
    """
    The authentication backend with which users of a hosted platform sign in with a password.

    It extends Django's ``ModelBackend``: after the password is accepted, :func:`verify_payment_status` checks the
    user's subscription. A hosted platform lists it in ``AUTHENTICATION_BACKENDS`` in place of
    ``django.contrib.auth.backends.ModelBackend``.

    If the subscription is inactive, :meth:`authenticate` raises ``PermissionDenied``, so that Django doesn't try the
    backends that follow, which might accept the password.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        """
        Return the user who has a username and password, if their subscription is active.

        :param request: The request, or None.
        :param username: The username.
        :param password: The password.
        :param kwargs: Passed to Django's ``ModelBackend.authenticate()``.
        :returns: The user, or None if the credentials are wrong.
        :raises PermissionDenied: If the subscription is inactive. Django's ``authenticate()`` then returns None.
        """
        user = super().authenticate(request, username, password, **kwargs)
        if user:
            # the authenticated user's own username and email: the username argument is whatever the
            # caller passed, which can be a User, and subscription_status_code() is cached by its arguments.
            # a custom user model may have no email field, so it is read with getattr().
            email = email_or_none(getattr(user, "email", None))
            if not verify_payment_status(user.get_username(), email):
                if request is not None:
                    # the Django admin's sign-in page shows it.
                    messages.error(request, inactive_subscription_message())
                raise PermissionDenied("The user's subscription is not active.")
        return user
