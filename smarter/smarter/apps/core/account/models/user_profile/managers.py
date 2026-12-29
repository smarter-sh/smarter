"""
The manager with which code asks for the rows that a user may see: the ``objects`` of UserProfile.

:class:`SmarterBaseModelManager` makes the permission queries of
:class:`~smarter.apps.core.account.models.user_profile.SmarterBaseQuerySetWithPermissions` available as
``UserProfile.objects.with_read_permission_for(user)``. The manager of owned resources extends it, in
:mod:`smarter.apps.core.account.models.metadata_with_ownership.managers`.
"""

from typing import Any, Sequence, overload

from django.contrib.auth.models import User
from django.db.models import Manager
from django.db.models.expressions import Combinable
from django.db.models.query import Prefetch

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .querysets import SmarterBaseQuerySetWithPermissions, _GenericTypeVar

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class SmarterBaseModelManager(Manager[_GenericTypeVar]):
    """
    The ``objects`` of UserProfile, and the base class of the managers of owned resources.

    It gives a model the permission queries of
    :class:`~smarter.apps.core.account.models.user_profile.SmarterBaseQuerySetWithPermissions`.
    :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModelManager` extends it with the rules for resources
    that have an owner.

    Its other methods, such as :meth:`filter` and :meth:`order_by`, are Django's own. They are defined here only so that
    type checkers know that the result is a SmarterBaseQuerySetWithPermissions. They check no permissions.
    """

    # --------------------------------------------------------------------------
    # Override base Manager methods to return SmarterBaseQuerySetWithPermissions
    # to ensure all queries go through the permission-aware queryset.
    # --------------------------------------------------------------------------
    def get_queryset(self) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return a queryset of all rows of the model, with the permission methods."""
        return SmarterBaseQuerySetWithPermissions(self.model, using=self._db)

    def filter(self, *args, **kwargs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return the rows that match the lookups.

        See Django's ``QuerySet.filter()``.
        """
        return self.get_queryset().filter(*args, **kwargs)

    def exclude(self, *args, **kwargs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return the rows that don't match the lookups.

        See Django's ``QuerySet.exclude()``.
        """
        return self.get_queryset().exclude(*args, **kwargs)

    def none(self) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return an empty queryset.

        See Django's ``QuerySet.none()``.
        """
        return self.get_queryset().none()

    def complex_filter(self, filter_obj) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """
        Return the rows that match a filter object.

        :param filter_obj: A ``Q`` object, or a dictionary of lookups.
        :returns: The rows.
        """
        return self.get_queryset().complex_filter(filter_obj)

    # pylint: disable=W0622
    def union(self, *other_qs, all=False) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """
        Combine the rows of this queryset and others.

        :param other_qs: The other querysets.
        :param all: Whether to keep duplicates.
        :returns: The rows.
        """
        return self.get_queryset().union(*other_qs, all=all)

    def intersection(self, *other_qs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return the rows that this queryset and all of the others contain."""
        return self.get_queryset().intersection(*other_qs)

    def difference(self, *other_qs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return the rows that none of the other querysets contains."""
        return self.get_queryset().difference(*other_qs)

    def select_for_update(
        self, nowait: bool = False, skip_locked: bool = False, of: Sequence[str] = (), no_key: bool = False
    ) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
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
    def select_related(self, clear: None, /) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]: ...

    @overload
    def select_related(self, *fields: str) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]: ...

    def select_related(self, *args, **kwargs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return a queryset that loads the given foreign keys in the same query, with a SQL join."""
        return self.get_queryset().select_related(*args, **kwargs)

    @overload
    def prefetch_related(self, clear: None, /) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]: ...

    @overload
    def prefetch_related(self, *lookups: str | Prefetch) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]: ...

    def prefetch_related(self, *args, **kwargs) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return a queryset that loads the given relations in one additional query each."""
        return self.get_queryset().prefetch_related(*args, **kwargs)

    def annotate(self, *args: Any, **kwargs: Any) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return a queryset that adds the given expressions to each row.

        See Django's ``QuerySet.annotate()``.
        """
        return self.get_queryset().annotate(*args, **kwargs)

    def alias(self, *args: Any, **kwargs: Any) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return a queryset on which the given expressions can be used in later calls, but aren't added to the rows."""
        return self.get_queryset().alias(*args, **kwargs)

    def order_by(self, *field_names: str | Combinable) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return a queryset that is sorted by the given fields."""
        return self.get_queryset().order_by(*field_names)

    def distinct(self, *field_names: str) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """Return a queryset without duplicate rows.

        See Django's ``QuerySet.distinct()``.
        """
        return self.get_queryset().distinct(*field_names)

    # --------------------------------------------------------------------------
    # Custom permission-based queryset methods for filtering by user_profile
    # read and ownership permissions.
    # --------------------------------------------------------------------------
    def with_read_permission_for(self, user: User) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """
        Return every row for a superuser, and none for anyone else.

        :param user: The user, or an ``AnonymousUser``. None isn't accepted.
        :returns: The rows.
        """
        logger.debug(
            "called for user: %s",
            user,
        )
        return self.get_queryset().with_read_permission_for(user)

    def with_ownership_permission_for(self, user: User) -> SmarterBaseQuerySetWithPermissions[_GenericTypeVar]:
        """
        Return every row for a superuser, and none for anyone else.

        :param user: The user. Any value that isn't a User gets no rows.
        :returns: The rows.
        """
        logger.debug(
            "called for user: %s",
            user,
        )
        return self.get_queryset().with_ownership_permission_for(user)


__all__ = [
    "SmarterBaseModelManager",
]
