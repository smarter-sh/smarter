# pylint: disable=C0302
"""
Ownership and sharing: the base class of the resources that belong to a user, and the queries that respect it.

Most things that people create in Smarter belong to someone: Jane's chatbot, the database connection that the IT
department maintains, a student's API key. Who the owner is decides who may change the resource, and together with its
``sharing`` and the account tree (ADR-036), who may use it. This module applies these rules in one place, so that each
kind of resource doesn't have its own.

**What it provides**

- :class:`MetaDataWithOwnershipModel`: the abstract base class of the owned kinds, e.g. ``LLMClient``, ``Secret`` and
  ``Proxy``. It adds the owner, the sharing, cached lookups, and :meth:`~MetaDataWithOwnershipModel.clone`.
- :class:`SmarterQuerySetWithPermissions`: the queries that return only what a user may read, or may manage.
- :class:`MetaDataWithOwnershipModelManager`: makes those queries available from each model's ``objects``.

**How it works**

A view lists the Secrets that a user may see with one call::

    Secret.objects.with_read_permission_for(request.user)

For each of the user's UserProfiles, the queryset finds the accounts whose resources that profile's account may read,
and keeps the rows that those accounts own. Finally, the model's :meth:`~MetaDataWithOwnershipModel.restrict_readable`
removes the private rows of other users.

**Rules**

- Use :meth:`~SmarterQuerySetWithPermissions.with_read_permission_for` to show or use a resource, and
  :meth:`~SmarterQuerySetWithPermissions.with_ownership_permission_for` to change or delete it.
- A plain ``filter()`` or ``get()`` checks nothing. Its caller is responsible for the permissions.
- A name is unique for one owner, not for an account: two users of one account may each have a ``support_bot``.
"""

from functools import cached_property
from typing import Any, Optional, Sequence, TypeVar, Union, overload

from cache_results import cache_results

# django stuff
from django.contrib.auth.models import AnonymousUser, User
from django.db import models
from django.db.models.expressions import Combinable
from django.db.models.query import Prefetch

from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .account import Account

# our stuff
from .budget import charge_authorization
from .user_profile import (
    SmarterBaseModelManager,
    SmarterBaseQuerySetWithPermissions,
    UserProfile,
)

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
    :meth:`MetaDataWithOwnershipModel.restrict_readable`.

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
        - Last, :meth:`MetaDataWithOwnershipModel.restrict_readable` removes what the model hides from the user: the
          private resources of other users, and for some kinds more, e.g. an LLMClient that only the platform's staff
          may use.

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

        The private resources are removed by :meth:`MetaDataWithOwnershipModel.restrict_manageable`. A user with several
        UserProfiles may manage what any of them may, without duplicates.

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
    The ``objects`` of every owned model, through which code asks for the resources that a person may see or manage.

    It is the entrance to the rules of :class:`SmarterQuerySetWithPermissions`, e.g.
    ``LLMClient.objects.with_read_permission_for(user)``. The managers of ``Secret`` and ``SmarterAuthToken`` extend it.

    Its other methods, such as :meth:`filter` and :meth:`order_by`, are Django's own. They are defined here only so that
    type checkers know that the result is a SmarterQuerySetWithPermissions, on which the permission methods can be
    called. They check no permissions.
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
        Return the resources that a user owns, in every account that they belong to.

        :param user: The user.
        :returns: The resources whose ``user_profile`` is one of the user's.
        """
        return self.get_queryset().owned_by(user)

    def shared_with(self, user: User) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Return the resources that a user may read, but doesn't own.

        :param user: The user.
        :returns: The other users' resources that :meth:`with_read_permission_for` returns.
        """
        return self.get_queryset().shared_with(user)

    def with_read_permission_for(self, user: Union[User, AnonymousUser, None]) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Return the resources that a user may read.

        See :meth:`SmarterQuerySetWithPermissions.with_read_permission_for` for the rules.

        :param user: The user. Any other value, e.g. an ``AnonymousUser`` or None, may read nothing.
        :returns: The resources. The queryset is empty for a user without a UserProfile.
        """
        return self.get_queryset().with_read_permission_for(user)

    def with_ownership_permission_for(
        self, user: Union[User, AnonymousUser, None]
    ) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Return the resources that a user may manage: change, deploy and delete.

        See :meth:`SmarterQuerySetWithPermissions.with_ownership_permission_for` for the rules.

        :param user: The user. Any other value, e.g. an ``AnonymousUser`` or None, may manage nothing.
        :returns: The resources. The queryset is empty for a user without a UserProfile.
        """
        return self.get_queryset().with_ownership_permission_for(user)


class MetaDataWithOwnershipModel(MetaDataModel):
    """
    The abstract base of everything that a user creates on Smarter, and therefore owns.

    Smarter calls these things resources. An LLMClient, a Provider, a Guardrail, a Connection, a Secret, a
    CustomDomain and an API key are all resources. Whatever a resource does, the same three questions arise about it,
    and this class answers them once for all of the models that extend it:

    - **Whose is it?** ``user_profile`` is its owner.
    - **Who else may see it?** ``sharing`` says whether it is private or shared.
    - **May it spend money?** :meth:`authorize` checks its budgets.

    **The owner is a UserProfile, not a User**

    A :class:`~smarter.apps.core.account.models.UserProfile` is one person's place in one account, so a resource
    belongs to a person and to an account at once. For example, an instructor who teaches two class sections owns the
    LLMClient of the morning section through one UserProfile, and that of the evening section through another. Neither
    class sees the other's.

    Because the name of a resource is unique per owner, two users can each have an LLMClient named
    ``homework_helper``. Deleting a UserProfile deletes every resource that it owns.

    **Private and shared**

    A private resource is visible to its owner, and to superusers. The administrators of its account can't see it. A
    shared resource can be read by the other users of its account, and by the accounts with which the account shares
    (see :class:`~smarter.apps.core.account.models.Account`). For example, an IT department shares its database
    Connection with the company, and keeps an experiment private.

    A new resource is private, except in the Smarter account, whose resources are shared with every account. A model
    whose rows must never be shared, such as an API key, sets ``sharing`` to None.

    **Fields**

    - ``user_profile``: the owner.
    - ``sharing``: ``private`` or ``shared``. See :class:`SharingChoices`.
    - The ``name``, ``description``, ``version``, tags and annotations are those of
      :class:`~smarter.apps.core.platform.models.MetaDataModel`.

    **Methods to start with**

    - ``objects.with_read_permission_for(user)`` and ``objects.with_ownership_permission_for(user)`` return the
      resources that a user may read, and those that the user may manage. Begin every query on behalf of a user with
      one of them.
    - :meth:`get_cached_object` and :meth:`get_cached_objects` find resources by their name and owner, from the cache.
      They don't check a user's permissions.
    - :meth:`is_visible_to` checks one resource that was found in another way.
    - :meth:`authorize` raises ``SmarterBudgetExceededError`` if a budget forbids further spending. Call it before
      every charge.

    **Example**

    .. code-block:: python

        # every Guardrail that a student may use: their own, and those that are shared with them.
        Guardrail.objects.with_read_permission_for(student)

    The class is abstract, and has no table of its own.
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
        Whether a resource is its owner's alone, or available to their colleagues.

        A user keeps a chatbot private while they work on it, and shares it when the team may use it. The owner sets it
        in the web console, or with ``sharing`` in the resource's manifest. The values are those of
        :data:`~smarter.lib.manifest.enum.SAMSharing`.

        - ``private``: only the owner and superusers may see it. The account's administrators may not.
        - ``shared``: every member of the owner's account may read and use it, and so may the members of the accounts
          that the account shares its resources with. Only the owner and the account's administrators may change it.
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
        Return the sharing of a new resource that doesn't specify one.

        :param user_profile: The new resource's owner.
        :returns: ``shared`` in the Smarter account, whose resources are meant for every account, and ``private`` in any
            other.
        """
        if user_profile.account.account_number == SMARTER_ACCOUNT_NUMBER:
            return cls.SharingChoices.SHARED
        return cls.SharingChoices.PRIVATE

    @classmethod
    def exclude_private(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Remove other users' private resources from a queryset, unless the user is a superuser.

        :param queryset: Resources of this model.
        :param user: The user.
        :returns: The user's own resources, and the shared ones. Nothing is removed for a superuser, or for a model that
            can't be shared, i.e. one that sets ``sharing`` to None.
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
        Remove the resources that this model hides from a user who could otherwise read them.

        Here, those are other users' private resources. A kind with more rules overrides the method, e.g.
        ``LLMClient``, which also hides an LLMClient that only the platform's staff may use.

        :meth:`SmarterQuerySetWithPermissions.with_read_permission_for` calls it last. Code that finds resources by
        their account, rather than by a user's permissions, must call it itself.

        :param queryset: The resources of the accounts that the user may read.
        :param user: The user.
        :returns: The resources that the user may read.
        """
        return cls.exclude_private(queryset, user)

    @classmethod
    def restrict_manageable(
        cls, queryset: "SmarterQuerySetWithPermissions[Any]", user: User
    ) -> "SmarterQuerySetWithPermissions[Any]":
        """
        Remove the private resources of an account's members from what the account's administrators may manage.

        :meth:`SmarterQuerySetWithPermissions.with_ownership_permission_for` calls it last.

        :param queryset: The resources that the user owns or administers.
        :param user: The user.
        :returns: The resources that the user may manage.
        """
        return cls.exclude_private(queryset, user)

    def is_visible_to(self, user: Optional[object]) -> bool:
        """
        Return whether this resource may be shown to a user, once their account is known to be allowed to read it.

        It applies :meth:`restrict_readable` to one resource. The caller must already have checked the account. Unless
        the resource is the user's own, it queries the database.

        :param user: The user, or an anonymous user.
        :returns: False for another user's private resource, unless the user is a superuser. An anonymous user may see a
            resource that is shared, or whose kind can't be shared.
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

        Call it before spending on the resource. Looking a resource up, or checking that it is ready, doesn't call it,
        so a resource whose budget is exceeded can still be viewed and managed. It does nothing for a kind that is never
        charged.

        :raises SmarterBudgetExceededError: If a budget's lock forbids charges to the resource.
        """
        if not self.is_billable_resource:
            return None
        charge_authorization(self.record_locator, self.__class__.__name__)  # type: ignore

    @cached_property
    def ready(self) -> bool:
        """
        Return whether the resource is saved and has an owner.

        A kind that needs more, such as a deployment, overrides it. The answer is kept for the life of the instance.

        :returns: True if the resource can be used.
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

        It checks no permissions. Use :meth:`SmarterQuerySetWithPermissions.with_read_permission_for` or
        :meth:`is_visible_to` for that.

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

        # The cache key of each lookup below is built from its module, its qualified name and its arguments,
        # so each one stays a function defined here.

        # pylint: disable=W0613
        @cache_results(cls.cache_expiration)
        def _get_object_by_pk(pk: Optional[int], class_name: str = cls.__name__) -> "MetaDataWithOwnershipModel":
            """
            Cache :meth:`_fetch_by_pk`.

            :param pk: The resource's primary key.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resource.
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
            Cache :meth:`_fetch_by_name_and_user_profile`.

            :param name: The resource's name.
            :param user_profile_id: The id of the owner's profile.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resource.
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
            Cache :meth:`_fetch_by_name_and_account`.

            :param name: The resource's name.
            :param account_id: The account's id.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resource.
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
            Cache :meth:`_fetch_by_session_key`.

            :param session_key: The key of a chat session.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resource.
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
        Return the resources that a user profile owns, from the cache if they are there.

        **Example**::

            Secret.get_cached_objects(user_profile=user_profile)

        :param invalidate: Whether to clear the cached list first.
        :param user_profile: The owner's profile. Without it, the resources of every owner are returned.
        :param taggit: Whether to load the resources' tags too.
        :param kwargs: Passed to the base class's method, when there is no ``user_profile``.
        :returns: The resources.
        """

        # pylint: disable=W0613
        @cache_results(cls.cache_expiration)
        def _get_objects_for_user_profile_id(
            user_profile_id: int, class_name: str = cls.__name__
        ) -> models.QuerySet["MetaDataWithOwnershipModel"]:
            """
            Query the resources of one user profile, and cache them.

            :param user_profile_id: The id of the owner's profile.
            :param class_name: The model's name, which keeps the cache keys of different models apart.
            :returns: The resources.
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
        Return whether the model extends another model that has a table, as a proxy model or ``SqlConnection`` does.

        Abstract parents don't count, because they are only parts of the model, as ``LLMClient``'s are.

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
        Save the resource, and replace its cached copies.

        A new resource without a ``sharing`` gets :meth:`default_sharing`.

        After a change to an existing resource, the copies that :meth:`get_cached_object` and :meth:`get_cached_objects`
        hold are cleared and read again. A lookup that fails is ignored, because its old copy is already gone: a lookup
        by name and account fails, for example, when another member of the account owns a resource with the same name. A
        model that has a concrete parent (:meth:`has_concrete_parent`) skips this step.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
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
        Save a copy of this resource, with a new name, version or owner.

        The copy's ``sharing`` is not taken from this resource: it is that of any new resource of its owner
        (:meth:`default_sharing`), so a copy of a shared resource is usually private. The method copies the model's own
        fields. Its tags, and rows of other models that refer to it, aren't copied unless a subclass does so.

        :param new_name: The copy's name. Defaults to this name and " (clone)", with a number if the owner already has
            that one.
        :param new_version: The copy's version. Defaults to this version.
        :param user_profile: The copy's owner. Defaults to this owner.
        :returns: The copy.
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
