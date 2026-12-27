"""
Change Profile, in the web console's user menu: ``/api/web/account/user-profiles/``, which lists and selects profiles.

A user can have more than one :class:`~smarter.apps.core.account.models.UserProfile`, one for each account to which
they belong. An account is a group of people, such as a company, a functional area or a class section, so a student
who is enrolled in two courses has two profiles, and the resources that they create in one course stay separate from
those of the other. The console acts as one of them at a time, and these endpoints let the user switch.

- ``GET user-profiles/`` returns the user's profiles, and which one the console acts as: :class:`UserProfilesView`.
- ``POST user-profiles/select/`` selects the profile to act as for the rest of the session:
  :class:`UserProfileSelectView`.

**How it works**

The student's console acts as their newest profile until they choose another. When they choose the other course, the
console posts its ``userProfileId``. The view stores the id in the Django session, and every later request of the
session reads it from there: see :mod:`smarter.apps.core.account.session.profile_selection`. The console then reloads
the page, so that everything on it belongs to the chosen account.

A user can select only a profile of their own.
"""

from datetime import datetime
from http import HTTPStatus

from django import http
from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

from smarter.apps.core.account.models import User, UserProfile, get_resolved_user
from smarter.apps.core.account.session.profile_selection import (
    SELECTED_USER_PROFILE_SESSION_KEY,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class UserProfilesModel(BaseModel):
    """
    The base class of the request and responses of the console's Change Profile dialog.

    It sets the rules that they share: the JSON is camelCase, such as ``userProfileId``, and a field that a model
    doesn't define is refused, so a misspelled name in a request is an error instead of being ignored.
    """

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )


class UserProfileChoice(UserProfilesModel):
    """
    One of the profiles that a user can choose in the console's Change Profile dialog.

    A profile is the user's membership of one account, which can be a company, a functional area, a class section or
    any other group. An instructor who teaches two sections has two, and works in one of them at a time: the
    LLMClients and Secrets that they create for one section aren't mixed with those of the other. A
    ``UserProfilesApiResponse`` contains one ``UserProfileChoice`` for each of them. The dialog lists them by
    ``accountName``, and marks the one that ``isCurrent``.

    **Fields**

    - ``id``: the profile's id. To select the profile, send it as the ``userProfileId`` of a
      ``UserProfileSelectRequest``.
    - ``accountNumber`` and ``accountName``: the account's number, such as ``1234-5678-9012``, and the name of the
      group that it stands for, e.g. ``Biology 101, Section 2``.
    - ``createdAt``: when the user joined the account.
    - ``isCurrent``: whether the console acts as this profile. It is true for one profile at most.
    """

    id: int
    account_number: str
    account_name: str
    created_at: datetime
    is_current: bool


class UserProfilesApiResponse(UserProfilesModel):
    """
    A user's profiles, and which one the web console acts as.

    It is the response of both endpoints of the Change Profile dialog: ``GET /api/web/account/user-profiles/``, and
    ``POST /api/web/account/user-profiles/select/``, after which the selected profile is the current one.

    ``userProfiles`` has one ``UserProfileChoice`` for each account to which the user belongs, the newest first. The
    console acts as the first of them until the user selects another.
    """

    user_profiles: list[UserProfileChoice]

    @classmethod
    def for_user(cls, user: User, current_id: int | None) -> "UserProfilesApiResponse":
        """
        Return the profiles of a user, newest first.

        :param user: The user.
        :param current_id: The id of the profile that the web console acts as, or None if it isn't known.
        :returns: The response.
        """
        user_profiles = UserProfile.objects.filter(user=user).select_related("account").order_by("-pk")
        return cls(
            user_profiles=[
                UserProfileChoice(
                    id=user_profile.pk,
                    account_number=user_profile.account.account_number,
                    account_name=user_profile.account.company_name,
                    created_at=user_profile.created_at,
                    is_current=user_profile.pk == current_id,
                )
                for user_profile in user_profiles
            ]
        )


class UserProfileSelectRequest(UserProfilesModel):
    """
    The body of ``POST /api/web/account/user-profiles/select/``: the profile that the web console is to act as.

    ``userProfileId`` is the ``id`` of one of the user's own profiles, from a ``UserProfilesApiResponse``. The
    response to any other id is ``404``. The selection lasts until the session ends or the user selects another
    profile.
    """

    user_profile_id: int


def not_signed_in() -> http.JsonResponse:
    """
    Return the response to a request without a signed-in user.

    :class:`~smarter.apps.core.account.views.base.SmarterAuthenticatedNeverCachedWebView` already redirects an
    anonymous request to the login page, so this response is only for a user whom
    :func:`~smarter.apps.core.account.models.get_resolved_user` can't resolve.

    :returns: A ``401`` response.
    """
    return http.JsonResponse({"error": "Not signed in."}, status=HTTPStatus.UNAUTHORIZED)


class UserProfilesView(SmarterAuthenticatedNeverCachedWebView):
    """
    Return the signed-in user's profiles, and which one the web console acts as.

    Route: ``GET /api/web/account/user-profiles/``. The Change Profile dialog calls it when it opens. The response is
    a :class:`UserProfilesApiResponse`:

    .. code-block:: json

        {
            "userProfiles": [
                {
                    "id": 12,
                    "accountNumber": "1234-5678-9012",
                    "accountName": "Introduction to Prompt Engineering",
                    "createdAt": "2026-09-01T14:03:00Z",
                    "isCurrent": true
                }
            ]
        }
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the user's profiles, and which one is current.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`UserProfilesApiResponse`, as JSON; or ``401`` if the user can't be resolved.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User):
            return not_signed_in()
        try:
            current = UserProfile.get_cached_object(user=user)
        except UserProfile.DoesNotExist:
            current = None
        response = UserProfilesApiResponse.for_user(user, current.pk if current else None)
        return http.JsonResponse(response.model_dump(mode="json"), status=HTTPStatus.OK)


class UserProfileSelectView(SmarterAuthenticatedNeverCachedWebView):
    """
    Select the profile that the web console acts as, for the rest of the session.

    Route: ``POST /api/web/account/user-profiles/select/``. The body is a :class:`UserProfileSelectRequest`, whose
    profile must be one of the user's own. Its id is stored in the session, under
    :data:`~smarter.apps.core.account.session.profile_selection.SELECTED_USER_PROFILE_SESSION_KEY`. The response is
    the same as that of :class:`UserProfilesView`, with the selected profile as the current one. The console then
    reloads the page, so that everything on it belongs to that profile's account.
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Select one of the user's profiles, and store the selection in the session.

        :param request: The request, whose body is a :class:`UserProfileSelectRequest`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`UserProfilesApiResponse`, as JSON; ``400`` for an invalid body; ``404`` for a profile that
            isn't the user's; or ``401`` if the user can't be resolved.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User):
            return not_signed_in()
        try:
            body = UserProfileSelectRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid body from user %s: %s", user.pk, e)
            return http.JsonResponse({"error": "Invalid request body."}, status=HTTPStatus.BAD_REQUEST)
        if not UserProfile.objects.filter(pk=body.user_profile_id, user=user).exists():
            logger.warning(
                "user %s chose UserProfile %s, which isn't theirs",
                user.pk,
                body.user_profile_id,
            )
            return http.JsonResponse({"error": "Not one of your profiles."}, status=HTTPStatus.NOT_FOUND)
        request.session[SELECTED_USER_PROFILE_SESSION_KEY] = body.user_profile_id
        logger.info("user %s chose UserProfile %s", user.pk, body.user_profile_id)
        response = UserProfilesApiResponse.for_user(user, body.user_profile_id)
        return http.JsonResponse(response.model_dump(mode="json"), status=HTTPStatus.OK)
