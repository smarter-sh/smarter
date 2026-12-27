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
