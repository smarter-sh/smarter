"""
Finding owned resources by name and owner, from the cache.

A prompt needs an LLMClient, its Provider, its plugins and their Secrets, and each of them is looked up by name.
:class:`OwnedResourceLookups` answers from the cache, so that a busy LLMClient doesn't read the same rows from the
database for every message.

A name is unique only for one owner, so a lookup normally gives the owner too. The lookups check no permissions: that is
the task of the querysets, in :mod:`~smarter.apps.core.account.models.metadata_with_ownership.querysets`.
"""

from typing import TYPE_CHECKING, NamedTuple, Optional

from cache_results import CachedFunction, cache_results
from django.contrib.auth.models import User
from django.db import models

from smarter.apps.core.account.models.account import Account
from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .sharing import OwnedResourceSharing

if TYPE_CHECKING:
    from .model import MetaDataWithOwnershipModel

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class CachedLookups(NamedTuple):
    """
    The cached functions that find one resource of a model, one for each way to look it up.

    Calling one returns the resource, from the cache if it is there. Its ``invalidate()``, with the same arguments,
    removes the resource from the cache. Every argument is passed by name.
    """

    by_pk: CachedFunction[..., "MetaDataWithOwnershipModel"]
    """Finds a resource by ``pk``."""

    by_name_and_user_profile: CachedFunction[..., "MetaDataWithOwnershipModel"]
    """Finds a resource by ``name`` and ``user_profile_id``."""

    by_name_and_account: CachedFunction[..., "MetaDataWithOwnershipModel"]
    """Finds a resource by ``name`` and ``account_id``."""

    by_session_key: CachedFunction[..., "MetaDataWithOwnershipModel"]
    """Finds a resource by ``session_key``, for a model that has that field."""


class OwnedResourceLookups(OwnedResourceSharing):
    """
    The part of an owned resource that finds one by its name and owner, and keeps it in the cache.

    - :meth:`get_cached_object` returns one resource, e.g. ``Secret.get_cached_object(name="crm_api_key",
      user_profile=user_profile)``.
    - :meth:`get_cached_objects` returns every resource that a UserProfile owns.

    Saving a resource replaces its cached copies, which
    :meth:`~smarter.apps.core.account.models.metadata_with_ownership.MetaDataWithOwnershipModel.save` does. Deleting one
    removes them (:meth:`drop_cached_copies`). Code that
    changes a row in another way, such as with a queryset's ``update()``, must pass ``invalidate=True`` to the next
    lookup.

    The class is abstract. A model extends
    :class:`~smarter.apps.core.account.models.metadata_with_ownership.MetaDataWithOwnershipModel`, which includes it.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        abstract = True

    @classmethod
    def _resolve_owner(
        cls,
        invalidate: Optional[bool],
        user: Optional[User],
        user_profile: Optional[UserProfile],
        username: Optional[str],
        account: Optional[Account],
    ) -> tuple[Optional[User], Optional[UserProfile], Optional[Account]]:
        """
        Complete the owner arguments of :meth:`get_cached_object` from one another.

        A username, given without a user or a user profile, resolves the user profile and its user. A user
        profile fills in a missing user and account.

        :param invalidate: Whether to invalidate the cache of the user profile's lookup by username.
        :param user: The user, or None.
        :param user_profile: The user profile, or None.
        :param username: The username, or None.
        :param account: The account, or None.
        :returns: The user, the user profile and the account.
        """
        if username and not user and not user_profile:
            logger.debug(
                "Resolving user_profile from username: %s",
                mask_email(username),
            )
            user_profile = UserProfile.get_cached_object(invalidate=invalidate, username=username)
            user = user_profile.cached_user if user_profile else None

        if user_profile is not None and (not user or not account):
            logger.debug(
                "Resolving user and account from user_profile: %s",
                user_profile,
            )
            user = user or user_profile.cached_user
            account = account or user_profile.cached_account
        return user, user_profile, account

    @classmethod
    def _owned_object_queryset(cls, taggit: bool) -> models.QuerySet:
        """
        Return the model's queryset that selects the related user profile, account and user, for the cached lookups.

        :param taggit: Whether to prefetch the related tags as well.
        :returns: The queryset.
        """
        if taggit:
            queryset = cls.objects.prefetch_related("tags").select_related(
                "user_profile", "user_profile__account", "user_profile__user"
            )
        else:
            queryset = cls.objects.select_related("user_profile", "user_profile__account", "user_profile__user")
        return queryset

    @classmethod
    def _fetch_by_pk(cls, pk: Optional[int], taggit: bool) -> "MetaDataWithOwnershipModel":
        """
        Retrieve a model instance by primary key, uncached.

        :meth:`get_cached_object` caches it.

        :param pk: The primary key of the model instance to retrieve.
        :param taggit: Whether to prefetch the related tags.
        :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
        :raises SmarterValueError: If ``pk`` is not an integer.
        """
        if not isinstance(pk, int):
            raise SmarterValueError(
                f"{logging.SmarterFormattedText.text('MetaDataWithOwnershipModel') + ".get_cached_object()"} invalid pk value: {pk}. Expected an integer."
            )
        retval = cls._owned_object_queryset(taggit).get(pk=pk)
        logger.debug(
            "fetched %s - %s",
            type(retval).__name__,
            str(retval),
        )
        return retval

    @classmethod
    def _fetch_by_name_and_user_profile(
        cls, name: Optional[str], user_profile_id: Optional[int], taggit: bool, class_name: str
    ) -> "MetaDataWithOwnershipModel":
        """
        Retrieve a model instance by name and user profile, uncached.

        :meth:`get_cached_object` caches it.

        :param name: The name of the model instance to retrieve.
        :param user_profile_id: The id of the user profile associated with the model instance.
        :param taggit: Whether to prefetch the related tags.
        :param class_name: The name of the class, for the error message.
        :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
        :raises SmarterValueError: If more than one model instance matches.
        """
        try:
            retval = cls._owned_object_queryset(taggit).get(name=name, user_profile_id=user_profile_id)
            logger.debug(
                "fetched %s for name: %s and user_profile_id: %s",
                type(retval).__name__,
                name,
                user_profile_id,
            )
            return retval
        except cls.MultipleObjectsReturned as e:
            raise SmarterValueError(
                f"Multiple {class_name} objects found for name '{name}' and user profile id {user_profile_id}. This should not happen as there should be a unique constraint on name and user profile."
            ) from e

    @classmethod
    def _fetch_by_name_and_account(
        cls, name: Optional[str], account_id: Optional[int], taggit: bool, class_name: str
    ) -> "MetaDataWithOwnershipModel":
        """
        Retrieve a model instance by name and account, uncached.

        :meth:`get_cached_object` caches it.

        :param name: The name of the model instance to retrieve.
        :param account_id: The id of the account associated with the model instance.
        :param taggit: Whether to prefetch the related tags.
        :param class_name: The name of the class, for the error message.
        :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
        :raises SmarterValueError: If more than one model instance matches.
        """
        try:
            retval = cls._owned_object_queryset(taggit).get(name=name, user_profile__account_id=account_id)
            logger.debug(
                "fetched %s for name: %s and account_id: %s",
                type(retval).__name__,
                name,
                account_id,
            )
            return retval
        except cls.MultipleObjectsReturned as e:
            # names are unique per user profile, not per account: several users of the account may
            # each own a resource with this name.
            raise SmarterValueError(
                f"Multiple {class_name} objects found for name '{name}' and account id {account_id}: several users of the account own one with this name."
            ) from e

    @classmethod
    def _fetch_by_session_key(
        cls, session_key: Optional[str], taggit: bool, class_name: str
    ) -> "MetaDataWithOwnershipModel":
        """
        Retrieve a model instance by its own session_key field, uncached.

        :meth:`get_cached_object` caches it.

        :param session_key: The session key associated with the model instance.
        :param taggit: Whether to prefetch the related tags.
        :param class_name: The name of the class, for the error messages.
        :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
        :raises SmarterValueError: If the model has no session_key field, or more than one model instance matches.
        """
        # a model is found by its own session_key field, e.g. Prompt.session_key. Django's
        # sessions have no relation to a user, so a model without one can't be found this way.
        if not any(field.name == "session_key" for field in cls._meta.get_fields()):
            raise SmarterValueError(f"{class_name} has no session_key field, so it can't be found by session key.")
        try:
            retval = cls._owned_object_queryset(taggit).get(session_key=session_key)
            logger.debug(
                "fetched %s for session_key: %s",
                type(retval).__name__,
                session_key,
            )
            return retval
        except cls.MultipleObjectsReturned as e:
            raise SmarterValueError(
                f"Multiple {class_name} objects found for session_key '{session_key}'. This should not happen as session keys should be unique to a user session."
            ) from e

    @classmethod
    def _user_profile_of(
        cls, user: Optional[User], user_profile: Optional[UserProfile], account: Optional[Account]
    ) -> Optional[UserProfile]:
        """
        Return the user profile that owns the object: the given one, or else the user's in the account.

        A user profile is resolved only from a user: with only an account, :meth:`get_cached_object` looks up
        by name and account.

        :param user: The user, or None.
        :param user_profile: The user profile, or None.
        :param account: The account, or None.
        :returns: The user profile, the newest one if the user has several in the account, or None.
        """
        try:
            if not user_profile and user:
                user_profile = UserProfile.get_cached_object(user=user, account=account)
        except UserProfile.DoesNotExist:
            user_profile = None
        except UserProfile.MultipleObjectsReturned:
            user_profile = (
                UserProfile.objects.select_related("user", "account")
                .prefetch_related("tags")
                .filter(user=user, account=account)
                .order_by("-pk")
                .first()
            )
            logger.warning(
                "Multiple UserProfiles found for user %s and account %s. Defaulting to newest result: %s",
                user,
                account,
                user_profile,
            )
        return user_profile

    # pylint: disable=W0221
    @classmethod
    def _cached_lookups(cls, taggit: bool = True) -> CachedLookups:
        """
        Return the cached functions that find one resource of this model.

        The cache key of each is built from its module, its qualified name and its arguments, so the functions that one
        call returns read and invalidate the entries of those that another call returned.

        :param taggit: Whether a resource that isn't cached yet is read with its tags.
        :returns: The four functions.
        """

        @cache_results(cls.cache_expiration)
        def by_pk(pk: Optional[int], class_name: str = cls.__name__) -> "MetaDataWithOwnershipModel":
            """
            Cache :meth:`_fetch_by_pk`.

            :param pk: The resource's primary key.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resource.
            """
            return cls._fetch_by_pk(pk, taggit)

        @cache_results(cls.cache_expiration)
        def by_name_and_user_profile(
            name: Optional[str], user_profile_id: Optional[int], class_name: str = cls.__name__
        ) -> "MetaDataWithOwnershipModel":
            """
            Cache :meth:`_fetch_by_name_and_user_profile`.

            :param name: The resource's name.
            :param user_profile_id: The id of the owner's profile.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resource.
            """
            return cls._fetch_by_name_and_user_profile(name, user_profile_id, taggit, class_name)

        @cache_results(cls.cache_expiration)
        def by_name_and_account(
            name: Optional[str], account_id: Optional[int], class_name: str = cls.__name__
        ) -> "MetaDataWithOwnershipModel":
            """
            Cache :meth:`_fetch_by_name_and_account`.

            :param name: The resource's name.
            :param account_id: The account's id.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resource.
            """
            return cls._fetch_by_name_and_account(name, account_id, taggit, class_name)

        @cache_results(cls.cache_expiration)
        def by_session_key(session_key: Optional[str], class_name: str = cls.__name__) -> "MetaDataWithOwnershipModel":
            """
            Cache :meth:`_fetch_by_session_key`.

            :param session_key: The key of a chat session.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resource.
            """
            return cls._fetch_by_session_key(session_key, taggit, class_name)

        return CachedLookups(by_pk, by_name_and_user_profile, by_name_and_account, by_session_key)

    @classmethod
    def _cached_list(cls, taggit: bool = True) -> CachedFunction[..., models.QuerySet["MetaDataWithOwnershipModel"]]:
        """
        Return the cached function that lists the resources of one owner.

        :param taggit: Whether resources that aren't cached yet are read with their tags.
        :returns: The function, whose arguments are a ``user_profile_id`` and the ``class_name``.
        """

        # pylint: disable=W0613
        @cache_results(cls.cache_expiration)
        def for_user_profile_id(
            user_profile_id: int, class_name: str = cls.__name__
        ) -> models.QuerySet["MetaDataWithOwnershipModel"]:
            """
            Query the resources of one user profile, and cache them.

            :param user_profile_id: The id of the owner's profile.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resources.
            """
            return cls._owned_object_queryset(taggit).filter(user_profile_id=user_profile_id)

        return for_user_profile_id

    def drop_cached_copies(self) -> None:
        """
        Remove this resource from the cache: each copy of it, and its owner's list of resources.

        A receiver of ``post_delete`` calls it, so that a deleted resource can't be found any more, whichever code
        deleted it. Unlike a lookup with ``invalidate=True``, it reads nothing back into the cache. The deletion of a
        thousand resources would otherwise read their owner's list a thousand times.
        """
        cls = type(self)
        class_name = cls.__name__
        user_profile_id = self.user_profile_id  # type: ignore[attr-defined]
        account_ids = UserProfile.objects.filter(pk=user_profile_id).values_list("account_id", flat=True)
        lookups = cls._cached_lookups()
        lookups.by_pk.invalidate(pk=self.pk, class_name=class_name)
        lookups.by_name_and_user_profile.invalidate(
            name=self.name, user_profile_id=user_profile_id, class_name=class_name
        )
        lookups.by_name_and_account.invalidate(name=self.name, account_id=account_ids.first(), class_name=class_name)
        # only a few models, such as Prompt, have a session key.
        session_key = getattr(self, "session_key", None)
        if session_key:
            lookups.by_session_key.invalidate(session_key=session_key, class_name=class_name)
        if self.name:
            cls._cached_by_name().invalidate(self.name, class_name)
        cls._cached_list().invalidate(user_profile_id=user_profile_id, class_name=class_name)

    @classmethod
    def get_cached_object(
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        name: Optional[str] = None,
        user: Optional[User] = None,
        user_profile: Optional[UserProfile] = None,
        username: Optional[str] = None,
        account: Optional[Account] = None,
        session_key: Optional[str] = None,
        taggit=True,
        **kwargs,
    ) -> "MetaDataWithOwnershipModel":
        """
        Return one resource from the cache, or from the database if it isn't cached.

        The first of these that is given is used:

        1. ``pk``.
        2. ``session_key``, for a model that has that field, e.g. ``Prompt``.
        3. ``name``, with the owner: a ``user_profile``, a ``username``, or a ``user``, whose profile in ``account`` is
           used.
        4. ``name`` with only an ``account``, which finds the resource of any of its members.
        5. ``name`` alone, in the whole table.

        **Example**::

            Secret.get_cached_object(pk=123)
            Secret.get_cached_object(name="weather_key", user_profile=user_profile)
            Secret.get_cached_object(name="weather_key", account=account)

        It checks no permissions. Use
        :meth:`with_read_permission_for
        <smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_read_permission_for>`
        or :meth:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.is_visible_to`
        for that.

        :param args: Passed to the base class's method.
        :param invalidate: Whether to clear the cached copy first, so that the resource is read from the database.
        :param pk: The resource's primary key.
        :param name: The resource's name.
        :param user: The owner. Without an ``account``, the profile that they chose in the web console is used, or else
            their newest.
        :param user_profile: The owner's profile.
        :param username: The owner's username. It is ignored if ``user`` or ``user_profile`` is given.
        :param account: The account.
        :param session_key: The key of a chat session.
        :param taggit: Whether to load the resource's tags too.
        :param kwargs: Passed to the base class's method.
        :returns: The resource. It is never None.
        :raises ~django.core.exceptions.ObjectDoesNotExist: The model's ``DoesNotExist``, if no resource matches.
        :raises SmarterValueError: If several members of the account own a resource with the name, or the model has no
            ``session_key``.
        """
        user, user_profile, account = cls._resolve_owner(invalidate, user, user_profile, username, account)

        lookups = cls._cached_lookups(taggit)
        logger.debug(
            "called with pk: %s, name: %s, user: %s, user_profile: %s, username: %s, account: %s",
            pk,
            name,
            user,
            user_profile,
            mask_email(username),
            account,
        )

        # an argument that wasn't given is None: its lookup never cached anything, so there is nothing to invalidate.
        if invalidate:
            lookups.by_pk.invalidate(pk=pk, class_name=cls.__name__)
            lookups.by_name_and_user_profile.invalidate(
                name=name, user_profile_id=user_profile.pk if user_profile else None, class_name=cls.__name__
            )
            lookups.by_name_and_account.invalidate(
                name=name, account_id=account.pk if account else None, class_name=cls.__name__
            )
            lookups.by_session_key.invalidate(session_key=session_key, class_name=cls.__name__)

        if pk:
            retval = lookups.by_pk(pk=pk, class_name=cls.__name__)
            return retval

        if session_key:
            retval = lookups.by_session_key(session_key=session_key, class_name=cls.__name__)
            return retval

        user_profile = cls._user_profile_of(user, user_profile, account)

        if user_profile:
            # call this regardless of whether name is provided.
            retval = lookups.by_name_and_user_profile(
                name=name, user_profile_id=user_profile.pk, class_name=cls.__name__
            )
            return retval
        elif account:
            retval = lookups.by_name_and_account(name=name, account_id=account.pk, class_name=cls.__name__)
            return retval

        # no ownership info provided, so fall back to the super().
        return super().get_cached_object(*args, invalidate=invalidate, pk=pk, name=name, **kwargs)  # type: ignore[return-value]

    @classmethod
    def get_cached_objects(
        cls, invalidate: Optional[bool] = False, user_profile: Optional[UserProfile] = None, taggit=True, **kwargs
    ) -> models.QuerySet["MetaDataWithOwnershipModel"]:
        """
        Return the resources that a user profile owns, from the cache if they are there.

        **Example**::

            Secret.get_cached_objects(user_profile=user_profile)

        :param invalidate: Whether to clear the cached list first.
        :param user_profile: The owner's profile. Without it, the resources of every owner are returned.
        :param taggit: Whether to load the resources' tags too.
        :param kwargs: Passed to the base class's method, when there is no ``user_profile``.
        :returns: The resources.
        """

        list_for_user_profile = cls._cached_list(taggit)
        if invalidate and user_profile:
            list_for_user_profile.invalidate(user_profile_id=user_profile.pk, class_name=cls.__name__)

        if user_profile:
            return list_for_user_profile(user_profile_id=user_profile.pk, class_name=cls.__name__)

        return super().get_cached_objects(invalidate=invalidate, **kwargs)  # type: ignore[return-value]


__all__ = [
    "OwnedResourceLookups",
]
