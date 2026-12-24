# pylint: disable=unused-argument
"""Authentication pipeline functions for account management."""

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

logger = logging.getSmarterLogger(__name__)
logger.debug(
    "is %s",
    SmarterHelperMixin().formatted_state_ready,
)

GetResponseCallable = Callable[[HttpRequest], HttpResponse]
AsyncGetResponseCallable = Callable[[HttpRequest], Awaitable[HttpResponse]]


class SmarterSocialAuthExceptionMiddleware(SocialAuthExceptionMiddleware, SmarterMiddlewareMixin):
    """Custom Social Auth Exception Middleware to handle specific exceptions during the social authentication pipeline."""

    def __init__(self, get_response=None):
        super().__init__(get_response)
        SmarterMiddlewareMixin.__init__(self, get_response)

    # the stubs of social_django say HttpResponse, but get_response may return any HttpResponseBase,
    # e.g. a StreamingHttpResponse.
    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:  # type: ignore[override]

        if self.async_mode:
            return self.__acall__(request)

        return self.get_response(request)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:

        logger.debug("Request received: %s %s", request.method, request.path)

        get_response = cast(AsyncGetResponseCallable, self.get_response)
        return await get_response(request)

    def process_exception(self, request, exception):
        """
        Redirect to the "account already associated" page when a social account belongs to another user.

        :param request: The request.
        :param exception: The exception that social auth raised.
        :returns: The redirect for :class:`AuthAlreadyAssociated`, else the parent class's response.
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
        return super().process_exception(request, exception)


def create_user(strategy, details, backend, *args, user=None, **kwargs):
    """
    Custom user creation function to replace the default one in the social auth pipeline.

    This allows for additional customization during user creation if needed. The new user's
    UserProfile gets the request's language (:func:`smarter.apps.core.account.models.active_language`),
    which the web console chose from the language cookie or the browser's Accept-Language header,
    so that the welcome email is written in it.

    expecting details to contain the following:
    details={
        'username': 'lpm0073',
        'email': 'lpm0073@gmail.com',
        'fullname': 'Lawrence McDaniel',
        'first_name': 'Lawrence',
        'last_name': 'McDaniel'
    }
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
    Copy the first name, last name and email address that the provider sent onto the user, and save any change.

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
    Return the url of the profile image that the provider sent, if it answers a HEAD request.

    Google and LinkedIn (OpenID Connect) send the image as ``picture``, GitHub as ``avatar_url``.

    :param response: The provider's response, or None.
    :returns: The url, or None if the provider sent none, or it doesn't answer 200.
    :rtype: Optional[str]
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
    Save the provider's profile image url in the user's profile, if it changed.

    :param user: The signed-in user.
    :param profile_image_url: The url, from :func:`provider_profile_image_url`.
    """
    user_profile: UserProfile
    try:
        user_profile = UserProfile.objects.get(user=user)
    except UserProfile.DoesNotExist:
        user_profile = UserProfile.objects.create(
            user=user, account=smarter_cached_objects.smarter_account, language=active_language()
        )
        logger.error("No UserProfile found for user: %s. This is a bug.", user)

    if user_profile.profile_image_url is None or user_profile.profile_image_url != profile_image_url:
        user_profile.profile_image_url = profile_image_url
        user_profile.save()
        get_cached_avatar_url(user_id=user.id, invalidate=True)
        logger.info("Updated profile image URL for user: %s", user)


def user_details(strategy, details, backend, *args, user=None, **kwargs):
    """
    Custom user details update function to replace the default one in the social auth pipeline.

    It updates the user's names and email address from the provider's details, and their profile's
    image url from the provider's image. The user's own uploaded image, ``UserProfile.profile_image``,
    takes precedence over that one.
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
    A pipeline function to redirect users with inactive accounts.

    (e.g., payment inactive) to a custom page.
    This is used in settings.SOCIAL_AUTH_PIPELINE for the following:

    1. when running a multitenant setup and the account is inactive (e.g., payment inactive),
       redirect the user to a custom page instead of allowing login.

    2. when a user.is_active is False, redirect to a custom page.
    """
    logger.debug(
        "called with strategy=%s, details=%s, user=%s, kwargs keys=%s",
        strategy,
        details,
        user,
        # kwargs["response"] is the OAuth provider's response, with its access token.
        sorted(kwargs),
    )
    request = strategy.request if hasattr(strategy, "request") else None
    if request and request.session.get("account_status") == "inactive":
        # clear the flag so it doesn't persist
        del request.session["account_status"]
        return redirect(AccountReverseNames.namespace + ":" + AccountReverseNames.ACCOUNT_INACTIVE)

    # Self-onboarded user who registered with oauth but their account is
    # not active.
    if user and hasattr(user, "is_active") and not user.is_active:
        return redirect(AccountReverseNames.namespace + ":" + AccountReverseNames.ACCOUNT_INACTIVE)

    # Continue the pipeline as normal
    return None
