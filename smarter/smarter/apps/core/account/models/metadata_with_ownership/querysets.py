"""The queries that return only the resources that a user may read, or may manage.

"Which Secrets may Jane see?" has the same answer in the web console, the API and the command line, because they all ask
:class:`SmarterQuerySetWithPermissions`. It applies the rules for superusers, for an account's administrators, for its
members, and for the accounts that share with each other (ADR-036). Finally, it lets the model remove the rows that its
own rules hide, such as other users' private ones.
"""

from typing import TYPE_CHECKING, TypeVar, Union

from django.contrib.auth.models import AnonymousUser, User
from django.db import models

from smarter.apps.core.account.models.user_profile import (
    SmarterBaseQuerySetWithPermissions,
    UserProfile,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

if TYPE_CHECKING:
    # pylint: disable=unused-import
    from .model import MetaDataWithOwnershipModel  # noqa: F401

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

_MT = TypeVar("_MT", bound="MetaDataWithOwnershipModel")
"""
The owned model that a queryset or a manager returns, for type checkers.

It lets ``Secret.objects.filter()`` be typed as a queryset of ``Secret``. See
`django-stubs <https://github.com/typeddjango/django-stubs>`_ on custom querysets.
"""


class SmarterQuerySetWithPermissions(SmarterBaseQuerySetWithPermissions[_MT]):
    """
    A list of owned resources that can be narrowed to what a certain person may see, or may manage.

    The same question from two people has different answers. When Jane lists the account's Secrets, she gets her own and
    those that colleagues share, and the account's administrator may manage hers if she shares them. This queryset
    contains those rules, so that a view asks "what may this user see?" and doesn't work it out itself.

    - **A superuser** may read and manage everything.
    - **An account's administrator** may read what any member may, and may manage their own resources and every shared
      one of the account.
    - **A member of an account** may read their own resources, and the shared ones of their account and of the accounts
      that share with it. They may manage only their own.
    - **Anyone who isn't signed in** may read and manage nothing.

    A user who belongs to several accounts gets the resources of all of them together. A user without a UserProfile gets
    nothing, even a superuser. A kind can have stricter rules of its own: see
    :meth:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.restrict_readable`.

    **Methods**

    - :meth:`with_read_permission_for` and :meth:`with_ownership_permission_for` apply these rules.
    - :meth:`owned_by` returns only the user's own resources, and :meth:`shared_with` only other people's that they may
      read.

    Each can follow a filter: ``Secret.objects.filter(name="weather_key").with_read_permission_for(user)``.

    See `Creating a manager with QuerySet methods
    <https://docs.djangoproject.com/en/6.0/topics/db/managers/#creating-a-manager-with-queryset-methods>`_ in Django's
    documentation, and `django-stubs <https://github.com/typeddjango/django-stubs>`_ on custom querysets.
    """

    def owned_by(self, user: User) -> "SmarterQuerySetWithPermissions[_MT]":
        """
        Return the resources that a user owns, in every account that they belong to.

        :param user: The user.
        :returns: The resources whose ``user_profile`` is one of the user's.
        """
        return self.filter(user_profile__user=user)

    def shared_with(self, user: User) -> "SmarterQuerySetWithPermissions[_MT]":
        """
        Return the resources that a user may read, but doesn't own.

        :param user: The user.
        :returns: The other users' resources that :meth:`with_read_permission_for` returns.
        """
        return self.exclude(user_profile__user=user).with_read_permission_for(user)

    def with_read_permission_for(self, user: Union[User, AnonymousUser, None]) -> "SmarterQuerySetWithPermissions[_MT]":
        """
        Return the resources that a user may read.

        - A superuser may read all of them.
        - Any other user may read those of their own account, and of the accounts that share with it: an account whose
          ``share_scope`` is the user's account or one of its ancestors. The Smarter account shares with every account.
          See :mod:`smarter.apps.core.account.hierarchy.sharing`.
        - Last,
          :meth:`restrict_readable
          <smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.restrict_readable>`
          removes what the model hides from the user: the private resources of other users, and for some kinds more,
          e.g. an LLMClient that only the platform's staff may use.

        A user with several UserProfiles may read what any of them may, without duplicates.

        :param user: The user. Any other value, e.g. an ``AnonymousUser`` or None, may read nothing.
        :returns: The resources. The queryset is empty for a user without a UserProfile.
        """
        # pylint: disable=C0415
        from smarter.apps.core.account.hierarchy.sharing import readable_account_ids

        if not isinstance(user, User):
            logger.debug(
                "user is not an instance of User: %s, model: %s",
                type(user).__name__,
                self.model.__name__,
            )
            return self.none()

        logger.debug(
            "called for user: %s",
            user,
        )

        def _get_for_user_profile(user_profile: UserProfile) -> models.QuerySet[_MT]:
            """
            Return the resources that a user may read through one of their profiles.

            :param user_profile: The profile.
            :returns: Every resource for a superuser, otherwise those of the profile's account and of the accounts that
                share theirs with it.
            """
            logger.debug(
                "checking permissions for user_profile: %s",
                user_profile,
            )
            if user_profile.user.is_superuser:
                logger.debug(
                    "user is superuser, returning all resources.",
                )
                return self.all()

            account_ids = readable_account_ids(user_profile.account_id)  # type: ignore[attr-defined]
            retval = self.filter(user_profile__account_id__in=account_ids)
            logger.debug(
                "user is not a superuser. Returning resources owned by account %s and the %s accounts that share with it.",
                user_profile.account.account_number,
                len(account_ids) - 1,
            )
            return retval

        request_user_profiles = UserProfile.get_cached_objects(user=user)
        if not request_user_profiles.exists():
            logger.debug(
                "no UserProfiles found for user: %s, returning empty queryset.",
                user,
            )
            return self.none()

        logger.debug(
            "found %s UserProfiles for user: %s, checking permissions for each profile.",
            request_user_profiles.count(),
            user,
        )

        qs = self.none()

        for request_user_profile in request_user_profiles:
            qs = qs | _get_for_user_profile(request_user_profile)

        qs_distinct = qs.distinct()
        restricted = self.model.restrict_readable(qs_distinct, user)
        logger.debug(
            "final queryset for user: %s",
            user,
        )
        return restricted

    def with_ownership_permission_for(
        self, user: Union[User, AnonymousUser, None]
    ) -> "SmarterQuerySetWithPermissions[_MT]":
        """
        Return the resources that a user may manage: change, deploy and delete.

        - A superuser may manage all of them.
        - An account's administrator may manage every resource in that account that isn't another user's private one.
          See :attr:`UserProfile.administers_account
          <smarter.apps.core.account.models.UserProfile.administers_account>`.
        - Any other user may manage only their own.

        The private resources are removed by
        :meth:`restrict_manageable
        <smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.restrict_manageable>`.
        A user with several UserProfiles may manage what any of them may, without duplicates.

        :param user: The user. Any other value, e.g. an ``AnonymousUser`` or None, may manage nothing.
        :returns: The resources. The queryset is empty for a user without a UserProfile.
        """
        logger.debug(
            "called for user: %s",
            user,
        )

        if not isinstance(user, User):
            logger.debug(
                "user is not an instance of User: %s",
                user,
            )
            return self.none()

        def _get_for_user_profile(user_profile: UserProfile) -> models.QuerySet[_MT]:
            """
            Return the resources that a user may manage through one of their profiles.

            :param user_profile: The profile.
            :returns: Every resource for a superuser, those of the account for its administrator, and otherwise the
                profile's own.
            """
            # superusers have ownership permission for all resources
            if user_profile.user.is_superuser:
                logger.debug(
                    "user is superuser, returning all resources.",
                )
                return self.all()

            # an account's administrators, by is_account_admin on this profile or by User.is_staff, have
            # ownership permission for every resource owned within this profile's account.
            if user_profile.administers_account:
                retval = self.filter(user_profile__account=user_profile.account)
                logger.debug(
                    "called for an administrator of the account: %s, returning resources.",
                    user_profile.user,
                )
                return retval

            # regular authenticated users have ownership permission only for resources they own
            retval = self.filter(user_profile=user_profile)
            logger.debug(
                "called for regular user: %s, returning resources.",
                user_profile.user,
            )
            return retval

        user_profiles = UserProfile.get_cached_objects(user=user)

        if not user_profiles.exists():
            logger.debug(
                "no UserProfiles found for user: %s, returning empty queryset.",
                user,
            )
            return self.none()

        logger.debug(
            "found %s UserProfiles for user: %s, checking ownership permissions for each profile.",
            user_profiles.count(),
            user,
        )

        qs = self.none()
        for user_profile in user_profiles:
            qs = qs | _get_for_user_profile(user_profile)

        qs_distinct = qs.distinct()
        restricted = self.model.restrict_manageable(qs_distinct, user)
        logger.debug(
            "final queryset for user: %s",
            user,
        )
        return restricted


__all__ = [
    "SmarterQuerySetWithPermissions",
]
