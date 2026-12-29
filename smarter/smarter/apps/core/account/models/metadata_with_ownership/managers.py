"""
The manager of every owned resource: the ``objects`` through which code asks what a user may see or manage.

:class:`MetaDataWithOwnershipModelManager` makes the queries of
:class:`~smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions` available from each
model, e.g. ``LLMClient.objects.with_read_permission_for(user)``. A kind with stricter rules, such as a Secret, extends
it.
"""

from typing import Any, Sequence, Union, overload

from django.contrib.auth.models import AnonymousUser, User
from django.db.models.expressions import Combinable
from django.db.models.query import Prefetch

from smarter.apps.core.account.models.user_profile import SmarterBaseModelManager

from .querysets import _MT, SmarterQuerySetWithPermissions


class MetaDataWithOwnershipModelManager(SmarterBaseModelManager[_MT]):
    """
    The ``objects`` of every owned model, through which code asks for the resources that a person may see or manage.

    It is the entrance to the rules of
    :class:`~smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions`, e.g.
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
        """Return a queryset of all rows of the model, with the permission methods."""
        return SmarterQuerySetWithPermissions(self.model, using=self._db)

    def filter(self, *args, **kwargs) -> SmarterQuerySetWithPermissions[_MT]:
        """Return the rows that match the lookups.

        See Django's ``QuerySet.filter()``.
        """
        return self.get_queryset().filter(*args, **kwargs)

    def exclude(self, *args, **kwargs) -> SmarterQuerySetWithPermissions[_MT]:
        """Return the rows that don't match the lookups.

        See Django's ``QuerySet.exclude()``.
        """
        return self.get_queryset().exclude(*args, **kwargs)

    def none(self) -> SmarterQuerySetWithPermissions[_MT]:
        """Return an empty queryset.

        See Django's ``QuerySet.none()``.
        """
        return self.get_queryset().none()

    def complex_filter(self, filter_obj) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Return the rows that match a filter object.

        :param filter_obj: A ``Q`` object, or a dictionary of lookups.
        :returns: The rows.
        """
        return self.get_queryset().complex_filter(filter_obj)

    # pylint: disable=W0622
    def union(self, *other_qs, all=False) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Combine the rows of this queryset and others.

        :param other_qs: The other querysets.
        :param all: Whether to keep duplicates.
        :returns: The rows.
        """
        return self.get_queryset().union(*other_qs, all=all)

    def intersection(self, *other_qs) -> SmarterQuerySetWithPermissions[_MT]:
        """Return the rows that this queryset and all of the others contain."""
        return self.get_queryset().intersection(*other_qs)

    def difference(self, *other_qs) -> SmarterQuerySetWithPermissions[_MT]:
        """Return the rows that none of the other querysets contains."""
        return self.get_queryset().difference(*other_qs)

    def select_for_update(
        self, nowait: bool = False, skip_locked: bool = False, of: Sequence[str] = (), no_key: bool = False
    ) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Return a queryset that locks its rows until the end of the transaction.

        See Django's ``QuerySet.select_for_update()``.

        :param nowait: Whether to raise an error, rather than wait, if another transaction has locked a row.
        :param skip_locked: Whether to leave out the rows that another transaction has locked.
        :param of: The related models whose rows are locked too, or none for all that are selected.
        :param no_key: Whether to use the weaker lock ``FOR NO KEY UPDATE``, which only PostgreSQL has.
        :returns: The queryset.
        """
        return self.get_queryset().select_for_update(nowait=nowait, skip_locked=skip_locked, of=of, no_key=no_key)

    @overload
    def select_related(self, clear: None, /) -> SmarterQuerySetWithPermissions[_MT]: ...

    @overload
    def select_related(self, *fields: str) -> SmarterQuerySetWithPermissions[_MT]: ...

    def select_related(self, *args, **kwargs) -> SmarterQuerySetWithPermissions[_MT]:
        """Return a queryset that loads the given foreign keys in the same query, with a SQL join."""
        return self.get_queryset().select_related(*args, **kwargs)

    @overload
    def prefetch_related(self, clear: None, /) -> SmarterQuerySetWithPermissions[_MT]: ...

    @overload
    def prefetch_related(self, *lookups: str | Prefetch) -> SmarterQuerySetWithPermissions[_MT]: ...

    def prefetch_related(self, *args, **kwargs) -> SmarterQuerySetWithPermissions[_MT]:
        """Return a queryset that loads the given relations in one additional query each."""
        return self.get_queryset().prefetch_related(*args, **kwargs)

    def annotate(self, *args: Any, **kwargs: Any) -> SmarterQuerySetWithPermissions[_MT]:
        """Return a queryset that adds the given expressions to each row.

        See Django's ``QuerySet.annotate()``.
        """
        return self.get_queryset().annotate(*args, **kwargs)

    def alias(self, *args: Any, **kwargs: Any) -> SmarterQuerySetWithPermissions[_MT]:
        """Return a queryset on which the given expressions can be used in later calls, but aren't added to the rows."""
        return self.get_queryset().alias(*args, **kwargs)

    def order_by(self, *field_names: str | Combinable) -> SmarterQuerySetWithPermissions[_MT]:
        """Return a queryset that is sorted by the given fields."""
        return self.get_queryset().order_by(*field_names)

    def distinct(self, *field_names: str) -> SmarterQuerySetWithPermissions[_MT]:
        """Return a queryset without duplicate rows.

        See Django's ``QuerySet.distinct()``.
        """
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

        See
        :meth:`with_read_permission_for
        <smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_read_permission_for>`
        for the rules.

        :param user: The user. Any other value, e.g. an ``AnonymousUser`` or None, may read nothing.
        :returns: The resources. The queryset is empty for a user without a UserProfile.
        """
        return self.get_queryset().with_read_permission_for(user)

    def with_ownership_permission_for(
        self, user: Union[User, AnonymousUser, None]
    ) -> SmarterQuerySetWithPermissions[_MT]:
        """
        Return the resources that a user may manage: change, deploy and delete.

        See
        :meth:`with_ownership_permission_for
        <smarter.apps.core.account.models.metadata_with_ownership.SmarterQuerySetWithPermissions.with_ownership_permission_for>`
        for the rules.

        :param user: The user. Any other value, e.g. an ``AnonymousUser`` or None, may manage nothing.
        :returns: The resources. The queryset is empty for a user without a UserProfile.
        """
        return self.get_queryset().with_ownership_permission_for(user)


__all__ = [
    "MetaDataWithOwnershipModelManager",
]
