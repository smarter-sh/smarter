# pylint: disable=C0302
"""
Account MetaDataWithOwnership Model
===================================

This module provides an abstract Django ORM base model and supporting classes for
resource ownership and permission management within the Smarter platform. It extends
the core metadata model to include ownership by user profiles and accounts, and
provides permission-aware querysets and managers for filtering resources based on
user access rights.

Classes
-------

- MetaDataWithOwnershipModel
    Abstract base model that adds ownership fields and logic to metadata models.
- MetaDataWithOwnershipModelManager
    Custom manager that returns permission-aware querysets.
- SmarterQuerySetWithPermissions
    QuerySet subclass with methods for filtering by read and ownership permissions.

Features
--------

- Ownership enforcement via foreign key to UserProfile.
- Permission-based filtering for read and management (ownership) access.
- Caching for optimized retrieval of model instances.
- Uniqueness constraints on resource name and owner.
- Integration with Smarter's custom logging and exception handling.

Usage
-----

This module is intended to be subclassed by concrete models that require
ownership and permission logic. Do not instantiate MetaDataWithOwnershipModel directly.

.. code-block:: python

    class MyResource(MetaDataWithOwnershipModel):
        # Define additional fields here
"""

from functools import cached_property
from typing import Any, Optional, Sequence, TypeVar, Union, overload

from cache_results import cache_results

# django stuff
from django.contrib.auth.models import AnonymousUser, User
from django.db import models
from django.db.models.expressions import Combinable
from django.db.models.query import Prefetch

# our stuff
from smarter.apps.core.account.models.budget import charge_authorization
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.models import MetaDataModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .account import Account
from .user_profile import (
    SmarterBaseModelManager,
    SmarterBaseQuerySetWithPermissions,
    UserProfile,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


_MT = TypeVar("_MT", bound="MetaDataWithOwnershipModel")
"""
Type variable for MetaDataWithOwnershipModel.

Used for type hinting in the
custom queryset and manager to ensure methods return the correct model type.

.. seealso::

    - django-stubs: Custom QuerySets <https://github.com/typeddjango/django-stubs>_
"""


class SmarterQuerySetWithPermissions(SmarterBaseQuerySetWithPermissions[_MT]):
    """
    Custom queryset for permission-based resource filtering by user profile.

    This queryset adds permission-aware filtering for resources owned by a specific user profile.

    .. seealso::

        - Django: Creating a manager with QuerySet methods <https://docs.djangoproject.com/en/6.0/topics/db/managers/#creating-a-manager-with-queryset-methods>_
        - django-stubs: Custom QuerySets <https://github.com/typeddjango/django-stubs>_
    """

    def owned_by(self, user: User) -> "SmarterQuerySetWithPermissions[_MT]":
        """
        Returns a queryset of resources owned by the given user profile.

        A resource is considered owned by a user profile if it is associated with that user profile through the `user_profile` foreign key.

        :param user: The user to check for ownership.
        :returns: A queryset of resources owned by the given user.
        """
        return self.filter(user_profile__user=user)

    def shared_with(self, user: User) -> "SmarterQuerySetWithPermissions[_MT]":
        """
        Returns a queryset of resources that are shared with the given user profile.

        A resource is considered shared with a user profile if it is not owned by that user profile, but the user profile has read permission for it.

        :param user: The user to check for shared resources.
        :returns: A queryset of resources shared with the given user.
        """
        return self.exclude(user_profile__user=user).with_read_permission_for(user)

    def with_read_permission_for(self, user: Union[User, AnonymousUser, None]) -> "SmarterQuerySetWithPermissions[_MT]":
        """
        Returns a queryset of resources that the authenticated user in the given request has read permission for.

        This method supports users with multiple UserProfiles. For each profile,
        it computes the set of resources the user can read, and combines all
        such querysets into a single result using the bitwise OR (|) operator.
        The final queryset is the union of all resources the user can read
        across all their profiles, with duplicates removed.

        Permission logic:
        - If the user is not authenticated, they have no access.
        - If the user is a superuser, they have access to all resources.
        - If the user is a regular authenticated user, they have access to resources that are owned in:

            - their own Account, OR
            - an Account that shares its resources with theirs: one whose ``share_scope`` is their Account or
              one of its ancestors. The Smarter account shares with every account.
              See :mod:`smarter.apps.core.account.utils.hierarchy`.

        - Last, the model may hide some of these from the user, with its
          :meth:`MetaDataWithOwnershipModel.restrict_readable`, e.g. an LLMClient that only the
          platform's staff may use.

        :param user: :class:`django.contrib.auth.models.User`
            The user to check. Any other value, e.g. an ``AnonymousUser``, gets an empty queryset.
        :returns: :class:`django.db.models.QuerySet`
            A queryset of this resource if the user has permission to read it, or an empty queryset if not.

        .. note::
            If the user has multiple UserProfiles, the result is the union of all resources they can read for each profile.
        """
        # pylint: disable=C0415
        from smarter.apps.core.account.utils.hierarchy import readable_account_ids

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
        Returns a queryset of resources that the authenticated user in the given request has full management (ownership) permission for.

        This method supports users with multiple UserProfiles. For each profile,
        it computes the set of resources the user can fully manage
        (ownership permission), and combines all such querysets into a single
        result using the bitwise OR (|) operator. The final queryset is the
        union of all resources the user can manage across all their profiles,
        with duplicates removed.

        Only users with staff or superuser status are permitted to manage
        resources. Superusers receive all resources. Staff users receive resources
        owned by their UserProfile or by any UserProfile within their Account.
        Regular users receive only resources they own.

        :param user: :class:`django.contrib.auth.models.User`
            The user to check. Any other value, e.g. an ``AnonymousUser``, gets an empty queryset.
        :returns: :class:`django.db.models.QuerySet`
            A queryset of this resource if the user has permission to fully manage it, or an empty queryset if not.

        .. note::
            If the user has multiple UserProfiles, the result is the union of all resources they can manage for each profile.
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


class MetaDataWithOwnershipModelManager(SmarterBaseModelManager[_MT]):
    """
    Custom manager for MetaDataWithOwnershipModel that returns a.

    SmarterQuerySetWithPermissions to enable permission-based filtering by
    user_profile.
    """

    # --------------------------------------------------------------------------
    # Override base Manager methods to return SmarterQuerySetWithPermissions
    # to ensure all queries go through the permission-aware queryset.
    # --------------------------------------------------------------------------
    def get_queryset(self) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions for the model."""
        return SmarterQuerySetWithPermissions(self.model, using=self._db)

    def filter(self, *args, **kwargs) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with the applied filter."""
        return self.get_queryset().filter(*args, **kwargs)

    def exclude(self, *args, **kwargs) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with the applied exclusion."""
        return self.get_queryset().exclude(*args, **kwargs)

    def none(self) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns an empty SmarterQuerySetWithPermissions."""
        return self.get_queryset().none()

    def complex_filter(self, filter_obj) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with the applied complex filter."""
        return self.get_queryset().complex_filter(filter_obj)

    # pylint: disable=W0622
    def union(self, *other_qs, all=False) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions representing the union of querysets."""
        return self.get_queryset().union(*other_qs, all=all)

    def intersection(self, *other_qs) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions representing the intersection of querysets."""
        return self.get_queryset().intersection(*other_qs)

    def difference(self, *other_qs) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions representing the difference of querysets."""
        return self.get_queryset().difference(*other_qs)

    def select_for_update(
        self, nowait: bool = False, skip_locked: bool = False, of: Sequence[str] = (), no_key: bool = False
    ) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with select_for_update applied."""
        return self.get_queryset().select_for_update(nowait=nowait, skip_locked=skip_locked, of=of, no_key=no_key)

    @overload
    def select_related(self, clear: None, /) -> SmarterQuerySetWithPermissions[_MT]: ...

    @overload
    def select_related(self, *fields: str) -> SmarterQuerySetWithPermissions[_MT]: ...

    def select_related(self, *args, **kwargs) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with select_related applied."""
        return self.get_queryset().select_related(*args, **kwargs)

    @overload
    def prefetch_related(self, clear: None, /) -> SmarterQuerySetWithPermissions[_MT]: ...

    @overload
    def prefetch_related(self, *lookups: str | Prefetch) -> SmarterQuerySetWithPermissions[_MT]: ...

    def prefetch_related(self, *args, **kwargs) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with prefetch_related applied."""
        return self.get_queryset().prefetch_related(*args, **kwargs)

    def annotate(self, *args: Any, **kwargs: Any) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with annotate applied."""
        return self.get_queryset().annotate(*args, **kwargs)

    def alias(self, *args: Any, **kwargs: Any) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with alias applied."""
        return self.get_queryset().alias(*args, **kwargs)

    def order_by(self, *field_names: str | Combinable) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with order_by applied."""
        return self.get_queryset().order_by(*field_names)

    def distinct(self, *field_names: str) -> SmarterQuerySetWithPermissions[_MT]:
        """Returns a SmarterQuerySetWithPermissions with distinct applied."""
        return self.get_queryset().distinct(*field_names)

    # --------------------------------------------------------------------------
    # Custom permission-based queryset methods for filtering by user_profile
    # read and ownership permissions.
    # --------------------------------------------------------------------------
    def owned_by(self, user: User) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Returns a queryset of resources owned by the given user profile.

        A resource is considered owned by a user profile if it is associated with that user profile through the `user_profile` foreign key.

        :param user: The user to check for ownership.
        :returns: A queryset of resources owned by the given user.
        """
        return self.get_queryset().owned_by(user)

    def shared_with(self, user: User) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Returns a queryset of resources that are shared with the given user.

        A resource is considered shared with a user if it is not owned by that user, but the user has read permission for it.

        :param user: The user to check for shared resources.
        :returns: A queryset of resources shared with the given user.
        """
        return self.get_queryset().shared_with(user)

    def with_read_permission_for(self, user: Union[User, AnonymousUser, None]) -> SmarterQuerySetWithPermissions[_MT]:
        """
        A custom Smarter pipeline for filtering any MetaDataWithOwnership queryset based on the Smarter permissions scheme for the authenticated user in the given request.

        Returns a queryset of the resource if the user has permission to read it,
        or an empty queryset if not.

        Permission logic:

        - If the user is not authenticated, they have no access.
        - If the user is a superuser, they have access to all resources.
        - If the user is a regular authenticated user, they have access to resources that are:
            - Owned by their UserProfile, OR
            - Owned by their Account admin UserProfile, OR
            - Owned by the Smarter admin UserProfile.

        :param user: :class:`django.contrib.auth.models.User`
            The user to check. Any other value, e.g. an ``AnonymousUser``, gets an empty queryset.
        :param queryset: Optional[:class:`django.db.models.QuerySet`]
            An optional queryset to filter. If not provided, the method will default to filtering all instances

        :returns: :class:`django.db.models.QuerySet`
            A queryset of this resource if the user has permission to read it, or an empty queryset
            if not.
        """
        return self.get_queryset().with_read_permission_for(user)

    def with_ownership_permission_for(
        self, user: Union[User, AnonymousUser, None]
    ) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Returns a queryset of resources that the authenticated user in the given request has full management (ownership) permission for.

        Permission logic:

        - If the user is not authenticated, they have no access.
        - If the user is a superuser, they have ownership permission for all resources.
        - If the user administers an account through one of their profiles
          (:attr:`UserProfile.administers_account <smarter.apps.core.account.models.UserProfile.administers_account>`:
          the profile's ``is_account_admin``, or ``User.is_staff``), they have ownership permission for every
          resource owned within that account.
        - If the user is a regular authenticated user, they have ownership permission only for resources they own.

        :param user: :class:`django.contrib.auth.models.User`
            The user to check. Any other value, e.g. an ``AnonymousUser``, gets an empty queryset.
        :returns: :class:`django.db.models.QuerySet`
            A queryset of this resource if the user has permission to fully manage it, or an empty queryset if not.
        """
        return self.get_queryset().with_ownership_permission_for(user)


class MetaDataWithOwnershipModel(MetaDataModel):
    """
    Abstract Django ORM base model that adds Account and.

    User ownership to a SAM Metadata model.

    This model extends `MetaDataModel` to include a foreign key
    relationship to the `UserProfile` model, establishing ownership of resources
    by a specific user profile. It also enforces uniqueness constraints on
    the combination of `user_profile` and `name` fields,

    :param user_profile: ForeignKey to :class:`smarter.apps.core.account.models.UserProfile`. The user profile that owns this resource.

    .. note::

        This is an abstract base class and should not be instantiated directly.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="%(app_label)s_%(class)s_unique"),
        ]

    objects: MetaDataWithOwnershipModelManager = MetaDataWithOwnershipModelManager()

    class SharingChoices(models.TextChoices):
        """
        Who may see a resource.

        The values are those of :data:`~smarter.lib.manifest.enum.SAMSharing`.
        """

        PRIVATE = "private", "Private"
        SHARED = "shared", "Shared"

    user_profile = models.ForeignKey(UserProfile, on_delete=models.CASCADE)

    #: Who may see the resource: its owner only, or also the members of the owner's account, and of the
    #: accounts that it shares its resources with. It is empty only until a new resource is saved, which
    #: sets :meth:`default_sharing`. A model whose rows can't be shared, e.g. Prompt, sets it to None,
    #: which removes the field.
    #: Example: "shared"
    sharing = models.CharField(max_length=16, choices=SharingChoices, default="", blank=True)

    @classmethod
    def default_sharing(cls, user_profile: UserProfile) -> str:
        """
        Return the sharing of a new resource that doesn't say which it has.

        :param user_profile: The new resource's owner.
        :returns: ``shared`` in the Smarter account, whose resources are for every account, and
            ``private`` in any other.
        """
        if user_profile.account.account_number == SMARTER_ACCOUNT_NUMBER:
            return cls.SharingChoices.SHARED
        return cls.SharingChoices.PRIVATE

    @classmethod
    def exclude_private(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Leave out other users' private resources, unless the user is a superuser.

        :param queryset: The resources, of this model.
        :param user: The user.
        :returns: The user's own resources, and the shared ones. All of them for a superuser, and for a
            model that can't be shared, i.e. one that sets ``sharing`` to None.
        """
        if cls.sharing is None:
            return queryset
        if user.is_superuser:
            return queryset
        is_shared = models.Q(sharing=cls.SharingChoices.SHARED)
        is_own = models.Q(user_profile__user=user)
        return queryset.filter(is_shared | is_own)

    @classmethod
    def restrict_readable(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Hide other users' private rows from a user.

        :meth:`SmarterQuerySetWithPermissions.with_read_permission_for` calls it last, after it has
        found the rows of the user's own account and of the Smarter account. A lookup that finds rows
        by their account, rather than by a user's permissions, calls it itself. A kind with more rules
        overrides it, e.g. :meth:`smarter.apps.frontoffice.llmclient.models.LLMClient.restrict_readable`, which
        also hides an LLMClient that only the platform's staff may use.

        :param queryset: The rows that the user's account and the Smarter account let them read.
        :param user: The user.
        :returns: The rows that the user may read.
        """
        return cls.exclude_private(queryset, user)

    @classmethod
    def restrict_manageable(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Hide the private rows of an account's members from the account's administrators.

        :meth:`SmarterQuerySetWithPermissions.with_ownership_permission_for` calls it last.

        :param queryset: The rows that the user owns, or administers.
        :param user: The user.
        :returns: The rows that the user may manage.
        """
        return cls.exclude_private(queryset, user)

    def is_visible_to(self, user: Optional[object]) -> bool:
        """
        Return whether a resource that was found by its owner or account may be shown to a user.

        It applies :meth:`restrict_readable` to one resource. The caller has already checked that the
        user's account may read it.

        **Side effects:** a database query, unless the resource is the user's own.

        :param user: The user, or an anonymous user.
        :returns: False for another user's private resource, unless the user is a superuser.
        """
        if not isinstance(user, User):
            # sharing is None for a model that can't be shared, e.g. a chat session.
            return self.sharing in (None, self.SharingChoices.SHARED)
        if self.user_profile.user_id == user.pk:  # type: ignore[attr-defined]
            return True
        rows = type(self).objects.filter(pk=self.pk)
        visible = type(self).restrict_readable(rows, user)
        return visible.exists()

    def authorize(self) -> None:
        """
        Check that no budget forbids charges to this resource.

        Call it before spending on it.

        It is not called when the resource is looked up, or checked for readiness, so that a
        resource whose budget is exceeded can still be viewed and managed.

        :raises SmarterBudgetExceededError: if a budget's resource lock forbids charges to it.
        """
        if not self.is_billable_resource:
            return None
        charge_authorization(self.record_locator, self.__class__.__name__)  # type: ignore

    @cached_property
    def ready(self) -> bool:
        """
        Returns True if the resource is ready for use, False otherwise.

        A resource is considered ready if it has been fully initialized and is in a usable state.
        This property can be overridden in subclasses to implement custom readiness checks.

        :returns: True if the resource is ready, False otherwise.
        :rtype: bool
        """
        retval = super().ready and self.user_profile is not None
        return retval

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
                username,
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
                f"{logging.SmarterFormattedText.text(MetaDataWithOwnershipModel.__name__) + ".get_cached_object()"} invalid pk value: {pk}. Expected an integer."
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
                type(retval).__class__.__name__,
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
                type(retval).__class__.__name__,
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
                type(retval).__class__.__name__,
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
        Retrieve a model instance using caching to optimize performance.

        Examples of retrieval patterns:

        .. code-block:: python

            # By primary key
            instance = MyModel.get_cached_object(pk=123)

            # By name and user profile
            instance = MyModel.get_cached_object(name="Resource Name", user_profile=user_profile)

            # By name and account
            instance = MyModel.get_cached_object(name="Resource Name", account=account)

        :param pk: The primary key of the model instance to retrieve.
        :param name: The name of the model instance to retrieve.
        :param user: The user associated with the model instance.
        :param user_profile: The user profile associated with the model instance.
        :param account: The account associated with the model instance.
        :param invalidate: Whether to invalidate the cache for this retrieval.

        :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
        :rtype: models.Model
        """
        user, user_profile, account = cls._resolve_owner(invalidate, user, user_profile, username, account)

        # The cache key of each lookup below is built from its module, its qualified name and its arguments,
        # so each one stays a function defined here.

        # pylint: disable=W0613
        @cache_results(cls.cache_expiration)
        def _get_object_by_pk(pk: Optional[int], class_name: str = cls.__name__) -> "MetaDataWithOwnershipModel":
            """
            Internal method to retrieve a model instance by primary key with caching.

            Prefetches related tags and selects related user profile, account, and
            user for optimal access. Handles most common SAM pk retrieval scenarios.

            :param pk: The primary key of the model instance to retrieve.
            :param class_name: The name of the class for logging purposes.
            :class_name: The name of the class for cache key purposes.
            :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
            :rtype: models.Model
            """
            logger.debug(
                "called with pk: %s, name: %s, user: %s, user_profile: %s, username: %s, account: %s",
                pk,
                name,
                user,
                user_profile,
                username,
                account,
            )
            return cls._fetch_by_pk(pk, taggit)

        @cache_results(cls.cache_expiration)
        def _get_object_by_name_and_user_profile(
            name: Optional[str], user_profile_id: Optional[int], class_name: str = cls.__name__
        ) -> "MetaDataWithOwnershipModel":
            """
            Internal method to retrieve a model instance by name and user profile with caching.

            Prefetches related tags and selects related user profile, account, and user for optimal access. Handles
            common SAM retrieval patterns for name/user.

            :param name: The name of the model instance to retrieve.
            :param user_profile_id: The id of the user profile associated with the model instance.
            :param class_name: The name of the class for cache key purposes.

            :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
            :rtype: models.Model
            """
            logger.debug(
                "called with pk: %s, name: %s, user: %s, user_profile: %s, username: %s, account: %s",
                pk,
                name,
                user,
                user_profile,
                username,
                account,
            )
            return cls._fetch_by_name_and_user_profile(name, user_profile_id, taggit, class_name)

        @cache_results(cls.cache_expiration)
        def _get_object_by_name_and_account(
            name: Optional[str], account_id: Optional[int], class_name: str = cls.__name__
        ) -> "MetaDataWithOwnershipModel":
            """
            Internal method to retrieve a model instance by name and account with caching.

            Prefetches related tags and selects related user profile, account, and user for optimal access. Handles
            common SAM retrieval patterns for name/account.

            :param name: The name of the model instance to retrieve.
            :param account_id: The id of the account associated with the model instance.
            :param class_name: The name of the class for cache key purposes.

            :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
            :rtype: models.Model
            """
            logger.debug(
                "called with pk: %s, name: %s, user: %s, user_profile: %s, username: %s, account: %s",
                pk,
                name,
                user,
                user_profile,
                username,
                account,
            )
            return cls._fetch_by_name_and_account(name, account_id, taggit, class_name)

        @cache_results(cls.cache_expiration)
        def _get_object_by_session_key(
            session_key: Optional[str], class_name: str = cls.__name__
        ) -> "MetaDataWithOwnershipModel":
            """
            Internal method to retrieve a model instance by session key with caching.

            Prefetches related tags and selects related user profile, account, and
            user for optimal access.

            :param session_key: The session key associated with the model instance.
            :param class_name: The name of the class for cache key purposes.

            :returns: The model instance if found, otherwise raises :class:`DoesNotExist`.
            :rtype: models.Model
            """
            logger.debug(
                "called with pk: %s, name: %s, user: %s, user_profile: %s, username: %s, account: %s",
                pk,
                name,
                user,
                user_profile,
                username,
                account,
            )
            return cls._fetch_by_session_key(session_key, taggit, class_name)

        # an argument that wasn't given is None: its lookup never cached anything, so there is nothing to invalidate.
        if invalidate:
            _get_object_by_pk.invalidate(pk=pk, class_name=cls.__name__)
            _get_object_by_name_and_user_profile.invalidate(
                name=name, user_profile_id=user_profile.pk if user_profile else None, class_name=cls.__name__
            )
            _get_object_by_name_and_account.invalidate(
                name=name, account_id=account.pk if account else None, class_name=cls.__name__
            )
            _get_object_by_session_key.invalidate(session_key=session_key, class_name=cls.__name__)

        if pk:
            retval = _get_object_by_pk(pk=pk, class_name=cls.__name__)
            return retval

        if session_key:
            retval = _get_object_by_session_key(session_key=session_key, class_name=cls.__name__)
            return retval

        user_profile = cls._user_profile_of(user, user_profile, account)

        if user_profile:
            # call this regardless of whether name is provided.
            retval = _get_object_by_name_and_user_profile(
                name=name, user_profile_id=user_profile.pk, class_name=cls.__name__
            )
            return retval
        elif account:
            retval = _get_object_by_name_and_account(name=name, account_id=account.pk, class_name=cls.__name__)
            return retval

        # no ownership info provided, so fall back to the super().
        return super().get_cached_object(*args, invalidate=invalidate, pk=pk, name=name, **kwargs)  # type: ignore[return-value]

    @classmethod
    def get_cached_objects(
        cls, invalidate: Optional[bool] = False, user_profile: Optional[UserProfile] = None, taggit=True, **kwargs
    ) -> models.QuerySet["MetaDataWithOwnershipModel"]:
        """
        Retrieve a list of MetaDataWithOwnershipModel instances associated with a user profile using caching.

        Example usage:

        .. code-block:: python

            # Retrieve MetaDataWithOwnershipModel instances for a user profile with caching
            models = MetaDataWithOwnershipModel.get_cached_objects(my_user_profile, invalidate=invalidate)

        :param invalidate: Whether to invalidate the cache for this retrieval.
        :type invalidate: bool, optional
        :param user_profile: The user profile for which to retrieve MetaDataWithOwnershipModel instances.
        :type user_profile: UserProfile, optional

        :returns: A queryset of MetaDataWithOwnershipModel instances associated with the user profile.
        :rtype: models.QuerySet["MetaDataWithOwnershipModel"]
        """

        # pylint: disable=W0613
        @cache_results(cls.cache_expiration)
        def _get_objects_for_user_profile_id(
            user_profile_id: int, class_name: str = cls.__name__
        ) -> models.QuerySet["MetaDataWithOwnershipModel"]:
            """
            Internal method to retrieve MetaDataWithOwnershipModel instances for a given user profile ID with caching.

            :param user_profile_id: The ID of the user profile for which to retrieve MetaDataWithOwnershipModel instances.
            :param class_name: The name of the class for cache key purposes.
            :returns: A queryset of MetaDataWithOwnershipModel instances associated with the user profile ID.
            :rtype: models.QuerySet["MetaDataWithOwnershipModel"]
            """
            logger.debug(
                "called for %s with user_profile: %s invalidate: %s",
                cls.__name__,
                user_profile,
                invalidate,
            )
            if taggit:
                return (
                    cls.objects.prefetch_related("tags")
                    .select_related("user_profile", "user_profile__account", "user_profile__user")
                    .filter(user_profile_id=user_profile_id)
                )
            else:
                return cls.objects.select_related("user_profile", "user_profile__account", "user_profile__user").filter(
                    user_profile_id=user_profile_id
                )

        if invalidate and user_profile:
            _get_objects_for_user_profile_id.invalidate(user_profile_id=user_profile.id, class_name=cls.__name__)  # type: ignore

        if user_profile:
            return _get_objects_for_user_profile_id(user_profile_id=user_profile.id, class_name=cls.__name__)  # type: ignore

        return super().get_cached_objects(invalidate=invalidate, **kwargs)  # type: ignore[return-value]

    @classmethod
    def has_concrete_parent(cls) -> bool:
        """
        Whether the model extends another model that has a table, e.g. a proxy model, or ``SqlConnection``.

        Abstract parents don't count: they only hold parts of the model, as ``LLMClient``'s do.

        :returns: True if one of the model's parents isn't abstract.
        """
        # cls.__mro__ lists the class itself, then every class that it extends. [1:] skips the class itself.
        for parent in cls.__mro__[1:]:
            options = getattr(parent, "_meta", None)
            if options is not None and not options.abstract:
                return True
        return False

    def save(self, *args, **kwargs):
        """
        Override save method to invalidate cache for this instance upon saving.

        This ensures that any updates to the instance are reflected in subsequent
        retrievals using the caching mechanism.

        Each invalidation drops a cached copy, then looks the row up again. A lookup that fails
        is ignored, because its cached copy is already gone: one by name finds nothing after a
        rename, and one by name and account finds several rows when other users of the account
        own a resource with the same name.

        :param args: Positional arguments for the save method.
        :param kwargs: Keyword arguments for the save method.
        """
        is_new = self.pk is None
        if is_new and self.sharing == "":
            self.sharing = self.default_sharing(self.user_profile)
        super().save(*args, **kwargs)
        if not is_new and not self.has_concrete_parent():
            self.__class__.get_cached_object(pk=self.pk, class_name=self.__class__.__name__, invalidate=True)
            try:
                self.__class__.get_cached_object(
                    name=self.name, user_profile=self.user_profile, class_name=self.__class__.__name__, invalidate=True
                )
            except self.__class__.DoesNotExist:
                pass
            try:
                self.__class__.get_cached_object(
                    name=self.name,
                    account=self.user_profile.account,
                    class_name=self.__class__.__name__,
                    invalidate=True,
                )
            except self.__class__.DoesNotExist:
                pass
            except SmarterValueError:
                # names are unique per user profile, not per account, so the lookup by name and account
                # finds several rows when other users of the account own a resource with this name.
                pass
            try:
                self.__class__.get_cached_objects(invalidate=True, user_profile=self.user_profile)
            except self.__class__.DoesNotExist:
                pass

    def clone(
        self,
        new_name: Optional[str] = None,
        new_version: Optional[str] = None,
        user_profile: Optional[UserProfile] = None,
    ) -> "MetaDataWithOwnershipModel":
        """
        Create a clone of this instance with a new name, version, and/or user profile.

        The clone has the sharing of a new resource of its owner, whether or not this one is shared. See
        :meth:`default_sharing`.

        :param new_name: The name for the cloned instance. If not provided, the original name will be suffixed with " (clone)".
        :param new_version: The version for the cloned instance. If not provided, the original version will be used.
        :param user_profile: The user profile for the cloned instance. If not provided, the original user profile will be used.

        :returns: A new instance of MetaDataWithOwnershipModel that is a clone of this instance with the specified changes.
        :rtype: MetaDataWithOwnershipModel
        """
        logger.debug(
            "called with new_name: %s, new_version: %s, user_profile: %s",
            new_name,
            new_version,
            user_profile,
        )
        user_profile = user_profile or self.user_profile
        if not new_name:
            new_name = f"{self.name} (clone)"
            i = 0
            while True:
                try:
                    self.__class__.objects.get(name=new_name, user_profile=user_profile)
                    i += 1
                    new_name = f"{self.name} (clone {i})"
                except self.__class__.DoesNotExist:
                    break

        clone_kwargs = {
            "name": new_name,
            "version": new_version or self.version,
            "user_profile": user_profile,
        }
        clone_kwargs.update(
            {
                field.name: getattr(self, field.name)
                for field in self._meta.fields
                if field.name not in clone_kwargs
                and field.name not in ("id", "pk", "created_at", "updated_at", "sharing")
                and not field.auto_created
            }
        )
        retval = self.__class__.objects.create(**clone_kwargs)
        logger.debug(
            "created new instance: %s",
            retval,
        )
        return retval

    def __str__(self) -> str:
        return f"{self.pk} {self.name} (owned by {self.user_profile})"

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} pk={self.pk} name={self.name} version={self.version} user_profile={self.user_profile}>"


__all__ = ["MetaDataWithOwnershipModel", "MetaDataWithOwnershipModelManager", "SmarterQuerySetWithPermissions"]
