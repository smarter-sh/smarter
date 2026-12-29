# pylint: disable=unused-argument
"""
Smarter's steps of the social sign-in pipeline: what happens after a user returns from Google or GitHub.

After the provider has confirmed who the user is, ``social_core`` calls the functions of
``settings.SOCIAL_AUTH_PIPELINE`` in order. Most of them are its own. This module replaces three, because Smarter users
need a profile in an account, and must be approved before they can use the platform:

1. :func:`create_user` creates a user on the first sign-in, with a profile in the Smarter account. The user is inactive.
2. :func:`user_details` copies the user's name, email address and profile image from the provider, on every sign-in.
3. :func:`redirect_inactive_account` sends an inactive user to the page ``/account/inactive/`` instead of signing them
   in.

A new user therefore sees the inactive account page after the first sign-in, until an administrator activates them.

:class:`SmarterSocialAuthExceptionMiddleware` handles the errors that the pipeline raises.
"""

from collections.abc import Awaitable, Callable
from typing import Optional, cast

import requests
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import redirect
from social_core.exceptions import AuthAlreadyAssociated
from social_django.middleware import SocialAuthExceptionMiddleware

from smarter.apps.core.account.caching import (
    get_cached_avatar_url,
    smarter_cached_objects,
)
from smarter.apps.core.account.models import UserProfile, active_language
from smarter.apps.core.account.urls import AccountReverseNames
from smarter.common.mixins import SmarterHelperMixin, SmarterMiddlewareMixin
from smarter.lib import logging

from .multitenant import InactiveSubscriptionError

logger = logging.getSmarterLogger(__name__)
logger.debug(
    "is %s",
    SmarterHelperMixin().formatted_state_ready,
)

GetResponseCallable = Callable[[HttpRequest], HttpResponse]
AsyncGetResponseCallable = Callable[[HttpRequest], Awaitable[HttpResponse]]


class SmarterSocialAuthExceptionMiddleware(SocialAuthExceptionMiddleware, SmarterMiddlewareMixin):
    """
    Middleware that shows a page instead of an error when a user can't sign in with Google or GitHub.

    ``social_core`` raises ``AuthAlreadyAssociated`` when a signed-in user tries to connect a Google or GitHub identity
    that belongs to another Smarter user. :meth:`process_exception` redirects that user to
    ``/account/already-associated/``, which explains the problem.

    On a hosted platform, the backends of :mod:`smarter.apps.core.account.auth.multitenant` raise
    ``InactiveSubscriptionError`` if the user's subscription is inactive. That user is redirected to
    ``/account/inactive/``. Every other exception is handled by the parent class, ``social_django``'s own middleware.

    ``settings.MIDDLEWARE`` includes the class. It supports synchronous and asynchronous requests, and doesn't alter
    requests that raise no exception.
    """

    def __init__(self, get_response=None):
        """
        Initialize both base classes.

        :param get_response: The next middleware or the view.
        """
        super().__init__(get_response)
        SmarterMiddlewareMixin.__init__(self, get_response)

    # the stubs of social_django say HttpResponse, but get_response may return any HttpResponseBase,
    # e.g. a StreamingHttpResponse.
    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:  # type: ignore[override]
        """
        Forward the request.

        ``process_exception()`` handles the exceptions of a failed sign-in.

        :param request: The request.
        :returns: The response, or an awaitable of it on an ASGI server.
        """
        if self.async_mode:
            return self.__acall__(request)

        return self.get_response(request)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Forward the request on an ASGI server.

        :param request: The request.
        :returns: The response.
        """
        logger.debug("Request received: %s %s", request.method, request.path)

        get_response = cast(AsyncGetResponseCallable, self.get_response)
        return await get_response(request)

    def process_exception(self, request, exception):
        """
        Return a redirect to the page that explains why the user can't sign in.

        :param request: The request.
        :param exception: The exception that the request raised.
        :returns: The redirect for ``AuthAlreadyAssociated`` and ``InactiveSubscriptionError``, or otherwise the parent
            class's response.
        """
        # strategy = getattr(request, "social_strategy", None)
        # if strategy is None or self.raise_exception(request, exception):
        #     return None

        if isinstance(exception, AuthAlreadyAssociated):
            logger.warning(
                "SmarterSocialAuthExceptionMiddleware: AssociationAlreadyExists for request=%s, exception=%s",
                request,
                exception,
            )
            return redirect(AccountReverseNames.namespace + ":" + AccountReverseNames.ACCOUNT_ALREADY_ASSOCIATED)
        if isinstance(exception, InactiveSubscriptionError):
            logger.info("a user with an inactive subscription was not signed in.")
            return redirect(AccountReverseNames.namespace + ":" + AccountReverseNames.ACCOUNT_INACTIVE)
        return super().process_exception(request, exception)


def create_user(strategy, details, backend, *args, user=None, **kwargs):
    """
    Create a user on their first social sign-in, with a profile in the Smarter account.

    It replaces ``social_core.pipeline.user.create_user`` in ``settings.SOCIAL_AUTH_PIPELINE``. The new user is inactive
    until an administrator activates them. The profile's language is that of the request
    (:func:`smarter.apps.core.account.models.active_language`), which comes from the language cookie or the browser's
    ``Accept-Language`` header, so that the welcome email is written in it.

    ``details`` is expected to contain::

        {
            "username": "jdoe",
            "email": "jdoe@example.com",
            "fullname": "Jane Doe",
            "first_name": "Jane",
            "last_name": "Doe",
        }

    A provider can omit the names, as GitHub sometimes does. They are then saved as empty strings.

    :param strategy: The Django strategy of ``social_django``, which creates the user.
    :param details: The user's details, which earlier steps collected from the provider.
    :param backend: The authentication backend of the provider.
    :param args: Unused.
    :param user: The existing user whom an earlier step found, or None.
    :param kwargs: The pipeline's other values. They are not logged, because they include the access token.
    :returns: ``user`` and ``is_new``, for the next steps. ``user`` is None if the details have no username.
    """
    if user:
        logger.debug("User already exists: %s", user)
        return {"is_new": False, "user": user}

    # a provider may leave out the user's names, e.g. GitHub, but the auth_user table's are not null.
    fields = {
        "username": details.get("username"),
        "email": details.get("email"),
        "first_name": details.get("first_name") or "",
        "last_name": details.get("last_name") or "",
    }
    if not fields["username"]:
        logger.error(
            "No fields available to create user. Received the following: strategy=%s, details=%s, backend=%s, user=%s, kwargs keys=%s",
            strategy,
            details,
            backend,
            user,
            # kwargs["response"] is the OAuth provider's response, with its access token.
            sorted(kwargs),
        )
        return {"is_new": False, "user": None}

    fields["is_active"] = False  # Ensure the user is inactive upon creation
    user = strategy.create_user(**fields)
    logger.info("Created new user: %s", user)
    # the browser's language, as the web console chose it for this request, is the user's preferred language.
    UserProfile.objects.create(user=user, account=smarter_cached_objects.smarter_account, language=active_language())
    return {
        "is_new": True,
        "user": user,
    }


def update_user_names(user, details) -> None:
    """
    Update a user's first name, last name and email address from the provider's details, and save any change.

    :param user: The signed-in user.
    :param details: The details that the social auth pipeline collected from the provider.
    """
    changed = False
    if details.get("first_name") and user.first_name != details["first_name"]:
        user.first_name = details["first_name"]
        changed = True
    if details.get("last_name") and user.last_name != details["last_name"]:
        user.last_name = details["last_name"]
        changed = True
    if details.get("email") and user.email != details["email"]:
        user.email = details["email"]
        changed = True

    if changed:
        user.save()
        logger.info("Updated user details for: %s", user)
    else:
        logger.debug("No changes detected for user: %s", user)


def provider_profile_image_url(response) -> Optional[str]:
    """
    Return the url of the profile image that the provider sent, if the image is available.

    Google and LinkedIn (OpenID Connect) send the url as ``picture``, and GitHub as ``avatar_url``. A ``HEAD`` request,
    with a timeout of one second, checks that the image exists.

    :param response: The provider's response, or None.
    :returns: The url, or None if the provider sent none or the url doesn't respond with 200.
    """
    response = response or {}
    profile_image_url = response.get("picture") or response.get("avatar_url")
    if not profile_image_url:
        return None

    logger.debug("Found profile image URL: %s", profile_image_url)

    # Validate the profile image URL by making a HEAD request
    try:
        head = requests.head(profile_image_url, timeout=1)
    except requests.RequestException as e:
        logger.error(
            "Exception occurred while fetching profile image from URL: %s. Exception: %s",
            profile_image_url,
            e,
        )
        return None
    if head.status_code != 200:
        logger.error(
            "Failed to fetch profile image from URL: %s. Status code: %s",
            profile_image_url,
            head.status_code,
        )
        return None
    logger.debug(
        "Successfully validated profile image URL: %s",
        profile_image_url,
    )
    return profile_image_url


def save_profile_image_url(user, profile_image_url: str) -> None:
    """
    Save the url of the provider's profile image in each of a user's profiles, one per account, if it changed.

    If the user has no profile, one is created in the Smarter account and an error is logged.

    :param user: The signed-in user.
    :param profile_image_url: The url, from :func:`provider_profile_image_url`.
    """
    user_profiles = list(UserProfile.objects.filter(user=user))
    if not user_profiles:
        user_profile = UserProfile.objects.create(
            user=user, account=smarter_cached_objects.smarter_account, language=active_language()
        )
        user_profiles.append(user_profile)
        logger.error("No UserProfile found for user: %s. This is a bug.", user)

    changed = False
    for user_profile in user_profiles:
        if user_profile.profile_image_url != profile_image_url:
            user_profile.profile_image_url = profile_image_url
            user_profile.save()
            changed = True

    if changed:
        get_cached_avatar_url(user_id=user.id, invalidate=True)
        logger.info("Updated profile image URL for user: %s", user)


def user_details(strategy, details, backend, *args, user=None, **kwargs):
    """
    Update the user from the provider's details, on every social sign-in.

    It replaces ``social_core.pipeline.user.user_details`` in ``settings.SOCIAL_AUTH_PIPELINE``. It updates the user's
    names and email address, and the image url of their profiles. An image that the user uploaded,
    ``UserProfile.profile_image``, still takes precedence over the provider's.

    :param strategy: Unused.
    :param details: The user's details, which earlier steps collected from the provider.
    :param backend: Unused.
    :param args: Unused.
    :param user: The user who is signing in, or None, in which case nothing is updated.
    :param kwargs: The pipeline's other values, of which ``response``, the provider's response, is used.
    :returns: None, so that the pipeline continues.
    """
    if user is None:
        logger.debug("No user provided to update.")
        return None

    update_user_names(user, details)

    profile_image_url = provider_profile_image_url(kwargs.get("response"))
    if not profile_image_url:
        return None

    save_profile_image_url(user, profile_image_url)
    return None


def redirect_inactive_account(strategy, details, *args, user=None, **kwargs):
    """
    Redirect an inactive user to the inactive account page, ``/account/inactive/``.

    It is the last step of ``settings.SOCIAL_AUTH_PIPELINE``. A response from a step stops the pipeline, so the user
    isn't signed in. A user is inactive, for example, after their first sign-in, until an administrator activates them.

    :param strategy: The Django strategy of ``social_django``, which is only logged.
    :param details: The user's details from the provider, of which only the names are logged.
    :param args: Unused.
    :param user: The user who is signing in, or None.
    :param kwargs: The pipeline's other values. Only their names are logged, because they include the access token.
    :returns: The redirect, or None, so that the pipeline continues.
    """
    logger.debug(
        "called with strategy=%s, details keys=%s, user=%s, kwargs keys=%s",
        strategy,
        # the values are personal data, e.g. the email address.
        sorted(details),
        user,
        # kwargs["response"] is the OAuth provider's response, with its access token.
        sorted(kwargs),
    )

    # Self-onboarded user who registered with oauth but their account is
    # not active.
    if user and hasattr(user, "is_active") and not user.is_active:
        return redirect(AccountReverseNames.namespace + ":" + AccountReverseNames.ACCOUNT_INACTIVE)

    # Continue the pipeline as normal
    return None
