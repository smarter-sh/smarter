# pylint: disable=W0707,W0718
"""
The REST api's user profiles, under ``/api/v1/accounts/user-profiles/``: list, read and delete them.

A :class:`~smarter.apps.core.account.models.UserProfile` is a user's membership of an account. For example, an
instructor who teaches two class sections is one user, with a profile in the account of each section. The resources
that they create belong to the profile, and not to the user, so those of one section stay separate from those of the
other. These views let a superuser inspect and end memberships. Everyone else is refused with ``403``, by the views'
base classes.

- :class:`UserProfileListView` serves ``GET /api/v1/accounts/user-profiles/``.
- :class:`UserProfileView` serves ``/api/v1/accounts/user-profiles/<user_profile_id>/``.

To add a user to an account, use :mod:`smarter.apps.core.account.api.v1.views.batch_create_users` or the web console.
The console's api also removes a user from an account with safeguards that ``DELETE`` doesn't have here: see
:mod:`smarter.apps.core.account.api.web.user_accounts`.
"""

from http import HTTPStatus
from typing import Optional

from django.http import (
    HttpResponseBadRequest,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404
from rest_framework.request import Request

from smarter.apps.core.account.contract.models import AccountApiProfile
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.lib import logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base import AccountListViewBase, AccountViewBase

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


# pylint: disable=W0613
class UserProfileView(AccountViewBase):
    """
    Read or delete one user profile.

    Route: ``/api/v1/accounts/user-profiles/<user_profile_id>/``, for superusers only. :meth:`get` returns an
    :class:`~smarter.apps.core.account.contract.models.AccountApiProfile`. :meth:`post` and :meth:`patch` answer
    ``400``, because the api neither creates nor changes profiles.

    :meth:`delete` ends the user's membership of the account. The user remains.
    """

    def get(self, request: Request, user_profile_id: int):
        """
        Return a user profile as JSON.

        :param request: The request.
        :param user_profile_id: The profile's id.
        :returns: The profile, as an :class:`~smarter.apps.core.account.contract.models.AccountApiProfile`.
        :raises Http404: If the profile doesn't exist.
        """
        user_profile = get_object_or_404(UserProfile.objects.select_related("user", "account"), pk=user_profile_id)
        return JsonResponse(AccountApiProfile.from_model(user_profile).model_dump(mode="json"))

    def post(self, request: Request, user_profile_id: Optional[int] = None):
        """
        Refuse to create a user profile, which this endpoint doesn't support.

        :param request: The request.
        :param user_profile_id: The id in the URL, which is ignored.
        :returns: A ``400`` response.
        """
        return HttpResponseBadRequest()

    def patch(self, request: Request, user_profile_id: Optional[int] = None):
        """
        Refuse to update a user profile, which this endpoint doesn't support.

        :param request: The request.
        :param user_profile_id: The id in the URL, which is ignored.
        :returns: A ``400`` response.
        """
        return HttpResponseBadRequest()

    def delete(self, request, user_profile_id: int):
        """
        Delete a user profile.

        :param request: The request.
        :param user_profile_id: The profile's id.
        :returns: A redirect to ``/``; ``400`` if the profile can't be deleted, for example because a protected row
            refers to it; or ``500`` for an unexpected error.
        :raises Http404: If the profile doesn't exist.
        """
        logger.debug(
            "called by %s with user_profile_id: %s",
            self.user_profile,
            user_profile_id,
        )
        user_profile = get_object_or_404(UserProfile, pk=user_profile_id)

        try:
            user_profile.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning(
                "refused for user_profile_id %s: %s",
                user_profile_id,
                type(e).__name__,
            )
            message = client_error_message(e, "The UserProfile could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error(
                "failed for user_profile_id %s",
                user_profile_id,
                exc_info=True,
            )
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the UserProfile."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        return HttpResponseRedirect("/")


class UserProfileListView(ContractListMixin, AccountListViewBase):
    """
    List the user profiles.

    Route: ``GET /api/v1/accounts/user-profiles/``, for superusers only. The response is a JSON list of
    :class:`~smarter.apps.core.account.contract.models.AccountApiProfile` models, which
    :class:`~smarter.apps.core.platform.api.contract.ContractListMixin` builds from the rows of :meth:`get_queryset`.
    The list covers every account, and isn't paginated. A user of several accounts has one row in each.
    """

    contract_model = AccountApiProfile

    def get_queryset(self):
        """
        Return every user profile for a superuser, or those of the user's account for anyone else.

        :returns: The profiles, by id. Empty for an anonymous request, and for a user who has no profile.
        """
        if not isinstance(self.user_profile, UserProfile):
            return UserProfile.objects.none()
        if not self.request:
            return UserProfile.objects.none()
        if not self.request.user.is_authenticated:  # type: ignore
            return UserProfile.objects.none()
        user_profiles = UserProfile.objects.select_related("user", "account").order_by("pk")
        if self.request.user.is_superuser:  # type: ignore
            return user_profiles
        return user_profiles.filter(account=self.user_profile.account)
