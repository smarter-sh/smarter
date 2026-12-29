# pylint: disable=W0613
"""
Finding a user's profile, from the cache.

Nearly every request needs the UserProfile of the person who makes it, and often that of an account's administrator too.
Reading them from the database each time would be slow, so :class:`UserProfileLookups` keeps them in the cache.

The interesting case is a person with several profiles. Code that knows the account asks for the profile in that
account. Code that knows only the person gets the profile that they chose in the web console's user menu, or else their
newest.

:class:`~smarter.apps.core.account.models.user_profile.UserProfile` extends the class, so its methods are called on
UserProfile: ``UserProfile.get_cached_object(user=user)``.
"""

from typing import TYPE_CHECKING, Optional

from cache_results import cache_results
from django.contrib.auth.models import User
from django.db import models
from django.db.models import QuerySet

from smarter.apps.core.account.models.account import Account
from smarter.apps.core.account.session.profile_selection import selected_user_profile_id
from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .managers import SmarterBaseModelManager

if TYPE_CHECKING:
    from .model import UserProfile

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class UserProfileLookups(MetaDataModel):
    """
    The part of a UserProfile that finds one: by its user, its account, or both.

    It answers three questions that arise throughout the platform, each from the cache:

    - **Which profile does this person work with?** :meth:`get_cached_object`, which takes the choice that they made in
      the web console into account (:meth:`get_selected_object`).
    - **To which accounts does this person belong?** :meth:`get_cached_objects` returns all of their profiles.
    - **Who represents this account?** :meth:`admin_for_account` returns its administrator.

    The class is abstract. :class:`~smarter.apps.core.account.models.user_profile.UserProfile` is the only model that
    extends it, and defines the fields that these methods query.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        abstract = True

    objects: SmarterBaseModelManager = SmarterBaseModelManager()

    @classmethod
    def admin_for_account(cls, account: Account) -> User:
        """
        Return the user who represents an account, creating one if the account has no users.

        It is the first of these that exists, the user with the lowest id if there are several:

        1. An administrator of the account, by ``is_account_admin`` or ``User.is_staff``.
        2. Any user of the account. An error is logged, because the account has no administrator.
        3. A new administrator of the account's own, from
           :func:`~smarter.apps.core.account.caching.get_cached_admin_user_for_account`. The platform's admin is never
           added to the account. The new user can't sign in until an operator sets their password.

        The answer is cached.

        :param account: The account.
        :returns: The user.
        """

        @cache_results(cls.cache_expiration)
        def _get_admin_for_account(account_id: int, class_name: str) -> Optional[User]:
            """
            Find the user in the database, or create one.

            The result is cached.

            :param account_id: The id of the account.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The user.
            """

            # the account's administrators: by UserProfile.is_account_admin, or by User.is_staff.
            admins = cls.objects.filter(account_id=account_id).filter(
                models.Q(is_account_admin=True) | models.Q(user__is_staff=True)
            )
            first_admin = admins.order_by("user__id").first()
            if first_admin is not None:
                return first_admin.user

            logger.error(
                "No admin found for account %s",
                account,
            )

            users = cls.objects.filter(account_id=account_id).order_by("user__id")
            first_user = users.first()
            if first_user is not None:
                return first_user.user

            logger.error(
                "No user for account %s",
                account,
            )
            # an account without members gets an administrator of its own, never the platform's admin, who would
            # otherwise belong to every such account.
            # pylint: disable=C0415
            from smarter.apps.core.account.caching import (
                get_cached_admin_user_for_account,
            )

            admin_user = get_cached_admin_user_for_account(account=account)  # type: ignore[arg-type]
            logger.warning(
                "Created an administrator for account %s.",
                account,
            )
            return admin_user

        return _get_admin_for_account(account_id=account.id, class_name=cls.__name__)  # type: ignore[return-value]

    @classmethod
    def get_selected_object(cls, user_id: Optional[int]) -> Optional["UserProfile"]:
        """
        Return the profile that a user chose to work as, in the web console's user menu.

        A user with several profiles chooses one with **Change Profile**, which stores its id in the session. During a
        request, the id is in :data:`~smarter.apps.core.account.session.profile_selection.selected_user_profile_id`. See
        :mod:`smarter.apps.core.account.session.profile_selection`.

        :param user_id: The id of the user whose profile is needed.
        :returns: The chosen profile, or None if this request has no choice, the profile belongs to another user, or it
            no longer exists.
        """
        profile_id = selected_user_profile_id.get()
        if not profile_id or not user_id:
            return None
        try:
            user_profile = cls.get_cached_object(pk=profile_id)
        except cls.DoesNotExist:
            logger.debug(
                "the chosen UserProfile %s no longer exists",
                profile_id,
            )
            return None
        if user_profile.user_id != user_id:  # type: ignore[attr-defined]
            return None
        return user_profile

    @classmethod
    def _fetch_by_user_and_account(
        cls,
        user_id: Optional[int],
        account_id: Optional[int],
        user: Optional[User],
        account: Optional[Account],
    ) -> "UserProfile":
        """
        Retrieve a user's profile in an account, uncached.

        :meth:`get_cached_object` caches it.

        :param user_id: The user's id.
        :param account_id: The account's id.
        :param user: The user, for the error message.
        :param account: The account, for the error message.
        :returns: The user profile.
        :raises UserProfile.DoesNotExist: If the user has no profile in the account.
        """
        try:
            retval = (
                cls.objects.prefetch_related("tags")
                .select_related("user", "account")
                .get(user_id=user_id, account_id=account_id)
            )
            logger.debug(
                "fetched %s for user_id: %s and account_id: %s",
                cls.__name__,
                user_id,
                account_id,
            )
            _ = retval.user
            _ = retval.account
            return retval
        except cls.DoesNotExist as e:
            logger.debug(
                "no %s found for user_id: %s, account_id: %s",
                cls.__name__,
                user_id,
                account_id,
            )
            raise cls.DoesNotExist(f"No UserProfile found for user {user} and account {account}") from e

    @classmethod
    def _fetch_by_user(
        cls,
        user_id: Optional[int],
        user: Optional[User],
        account: Optional[Account],
    ) -> "UserProfile":
        """
        Retrieve a user's profile, the newest one if they have several, uncached.

        :meth:`get_cached_object` caches it.

        :param user_id: The user's id.
        :param user: The user, for the error messages.
        :param account: The account, for the error messages.
        :returns: The user profile.
        :raises UserProfile.DoesNotExist: If the user has no profile.
        """
        try:
            retval = cls.objects.prefetch_related("tags").select_related("user", "account").get(user_id=user_id)
            logger.debug(
                "fetched %s for user_id: %s",
                cls.__name__,
                user_id,
            )
            _ = retval.user
            _ = retval.account
            return retval
        except cls.DoesNotExist as e:
            logger.debug(
                "no %s found for user_id: %s",
                cls.__name__,
                user_id,
            )
            raise cls.DoesNotExist(f"No UserProfile found for user {user} and account {account}") from e
        except cls.MultipleObjectsReturned as e:
            retval = (
                cls.objects.prefetch_related("tags")
                .select_related("user", "account")
                .filter(user_id=user_id)
                .order_by("-pk")
                .first()
            )
            # A user has one UserProfile per account, so this is expected:
            # without an account, the newest profile is the user's default.
            logger.debug(
                "user_id %s has more than one UserProfile. Defaulting to the newest: %s",
                user_id,
                retval,
            )
            if not retval:
                raise cls.DoesNotExist(
                    f"No UserProfile found for user {user} and account {account} after MultipleObjectsReturned exception."
                ) from e
            return retval

    @classmethod
    def _fetch_by_account(cls, account_id: Optional[int], account: Optional[Account]) -> Optional["UserProfile"]:
        """
        Retrieve the profile of an account's admin, uncached.

        :meth:`get_cached_object` caches it.

        :param account_id: The account's id.
        :param account: The account whose id is ``account_id``.
        :returns: The admin's profile, the account's first profile if the admin has several, or None.
        """
        admin_user = None
        try:
            # account is the instance whose id is account_id: the caller passes account.pk.
            admin_user = cls.admin_for_account(account)  # type: ignore[arg-type]
            retval = (
                cls.objects.prefetch_related("tags")
                .select_related("user", "account")
                .get(account_id=account_id, user=admin_user)
            )
            logger.debug(
                "fetched %s for account admin %s",
                cls.__name__,
                retval,
            )
            _ = retval.user
            _ = retval.account
            return retval
        except cls.DoesNotExist:
            logger.debug(
                "no %s found for account admin %s",
                cls.__name__,
                admin_user,
            )
            return None
        except cls.MultipleObjectsReturned:
            logger.error(
                "Multiple UserProfiles found for account_id %s. Defaulting to first result.",
                account_id,
            )
            return (
                cls.objects.prefetch_related("tags")
                .select_related("user", "account")
                .filter(account_id=account_id)
                .first()
            )

    @classmethod
    def _user_by_username(cls, username: str) -> User:
        """
        Retrieve a user by username.

        :param username: The username.
        :returns: The user.
        :raises User.DoesNotExist: If there is no user with this username.
        """
        try:
            user = User.objects.get(username=username)
            logger.debug(
                "fetched user by username: %s",
                mask_email(username),
            )
        except User.DoesNotExist as e:
            logger.error(
                "No user found with username %s.",
                mask_email(username),
            )
            raise User.DoesNotExist(f"No user found with username {username}") from e
        return user

    @classmethod
    def get_cached_object(
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        name: Optional[str] = None,
        user: Optional[User] = None,
        username: Optional[str] = None,
        account: Optional[Account] = None,
        **kwargs,
    ) -> "UserProfile":
        """
        Return one profile from the cache, or from the database if it isn't cached.

        What it returns depends on what is given:

        - ``user`` or ``username``, with an ``account``: the user's profile in that account.
        - ``user`` or ``username`` alone: the profile that the user chose in the web console for this request
          (:meth:`get_selected_object`), or else their newest.
        - ``account`` alone: the profile of the account's administrator (:meth:`admin_for_account`).
        - ``name`` or ``pk``: that profile.

        **Example**::

            UserProfile.get_cached_object(user=request.user)
            UserProfile.get_cached_object(user=user, account=account)

        :param args: Passed to the base class's method.
        :param invalidate: Whether to clear the cached copy first, so that the profile is read from the database.
        :param pk: The profile's primary key.
        :param name: The profile's name.
        :param user: The user.
        :param username: The user's username. It is ignored if ``user`` is given.
        :param account: The account.
        :param kwargs: Passed to the base class's method.
        :returns: The profile. It can be None only when ``account`` alone is given, and its administrator has no profile
            there.
        :raises UserProfile.DoesNotExist: If no profile matches.
        :raises ~django.core.exceptions.ObjectDoesNotExist: ``User.DoesNotExist``, if no user has the username.
        """

        # the cached functions take ids, not model instances: an argument is part of the cache key,
        # and a key must be built from plain values. The key is also built from the function's module
        # and qualified name, so each cached function stays defined here.
        @cache_results(cls.cache_expiration)
        def _get_object_by_user_and_account(
            user_id: Optional[int], account_id: Optional[int], class_name: str = cls.__name__
        ) -> "UserProfile":
            """
            Read a user's profile in an account from the database.

            The result is cached.

            :param user_id: The user's id.
            :param account_id: The account's id.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The profile.
            :raises UserProfile.DoesNotExist: If the user has no profile in the account, which isn't cached.
            """
            logger.debug(
                "called with pk: %s, name: %s, user_id: %s, username: %s, account_id: %s, invalidate: %s",
                pk,
                name,
                user_id,
                mask_email(username),
                account_id,
                invalidate,
            )
            return cls._fetch_by_user_and_account(user_id, account_id, user, account)

        @cache_results(cls.cache_expiration)
        def _get_object_by_user(user_id: Optional[int], class_name: str = cls.__name__) -> "UserProfile":
            """
            Read a user's profile from the database, when no account is given.

            The result is cached.

            :param user_id: The user's id.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The profile.
            :raises UserProfile.DoesNotExist: If the user has no profile, which isn't cached.
            """
            return cls._fetch_by_user(user_id, user, account)

        @cache_results(cls.cache_expiration)
        def _get_object_by_account(
            account_id: Optional[int], class_name: str = cls.__name__
        ) -> Optional["UserProfile"]:
            """
            Read the profile of an account's admin from the database.

            The result is cached, None included.

            :param account_id: The account's id.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The profile, or None if the account has no admin.
            """
            return cls._fetch_by_account(account_id, account)

        if username and not user:
            user = cls._user_by_username(username)

        user_id = user.pk if user else None
        account_id = account.pk if account else None

        # an argument that wasn't given is None: its lookup never cached anything, so there is nothing to invalidate.
        if invalidate:
            _get_object_by_user_and_account.invalidate(user_id=user_id, account_id=account_id, class_name=cls.__name__)
            _get_object_by_user.invalidate(user_id=user_id, class_name=cls.__name__)
            _get_object_by_account.invalidate(account_id=account_id, class_name=cls.__name__)

        if user or account:
            # None when only an account is given, and it has no admin profile. Callers test the
            # result, although the signature says UserProfile.
            retval: Optional["UserProfile"]
            if user and account:
                retval = _get_object_by_user_and_account(user_id, account_id, cls.__name__)
            elif user:
                # the profile that the user chose in the user menu, else their newest one.
                retval = cls.get_selected_object(user_id) or _get_object_by_user(
                    user_id=user_id, class_name=cls.__name__
                )
            else:
                retval = _get_object_by_account(account_id=account_id, class_name=cls.__name__)
            return retval  # type: ignore[return-value]

        return super().get_cached_object(*args, invalidate=invalidate, pk=pk, name=name, **kwargs)  # type: ignore[return-value]

    @classmethod
    def get_cached_objects(
        cls, invalidate: Optional[bool] = False, user: Optional[User] = None, **kwargs
    ) -> QuerySet["UserProfile"]:
        """
        Return the profiles of a user, one per account that they belong to, from the cache if they are there.

        :param invalidate: Whether to clear the cached list first. Without a ``user``, the profiles are always read from
            the database, so there is nothing to clear.
        :param user: The user. Without one, the profiles of every user are returned.
        :param kwargs: Filters on the profiles, as for Django's ``filter()``, e.g. ``account=account``. The filtered
            profiles are read from the database.
        :returns: The profiles.
        """

        @cache_results(cls.cache_expiration)
        def _get_objects_by_user(user_id: int, class_name: str = cls.__name__) -> QuerySet["UserProfile"]:
            """
            Read all profiles of a user from the database.

            The result is cached.

            :param user_id: The user's id, which is the cache key. The query itself uses the enclosing ``user``.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The profiles, with their tags, users and accounts.
            """
            logger.debug(
                "called with invalidate: %s,  user: %s, kwargs: %s",
                invalidate,
                user,
                kwargs,
            )
            retval = cls.objects.prefetch_related("tags").select_related("user", "account").filter(user=user)
            logger.debug(
                "fetched %s objects for user_id: %s. count: %s",
                cls.__name__,
                user_id,
                len(retval),
            )
            return retval

        user_profiles: QuerySet["UserProfile"]
        if isinstance(user, User):
            if invalidate:
                _get_objects_by_user.invalidate(user_id=user.pk, class_name=cls.__name__)  # type: ignore[call-arg]
            user_profiles = _get_objects_by_user(user_id=user.pk, class_name=cls.__name__)
        else:
            user_profiles = super().get_cached_objects(invalidate=invalidate)  # type: ignore[assignment]

        if kwargs:
            return user_profiles.filter(**kwargs)
        return user_profiles


__all__ = [
    "UserProfileLookups",
]
