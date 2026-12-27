"""
The queries of rows that only the platform's operators may list, and the base class of those of owned resources.

A list of UserProfiles is a list of the platform's users, so an ordinary user must not be able to browse it.
:class:`SmarterBaseQuerySetWithPermissions` returns every row to a superuser and none to anyone else. The querysets of
resources that belong to somebody extend it with finer rules, in
:mod:`smarter.apps.core.account.models.metadata_with_ownership.querysets`.
"""

from typing import TypeVar

from django.contrib.auth.models import User
from django.db import models
from django.db.models import QuerySet

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

_GenericTypeVar = TypeVar("_GenericTypeVar", bound="models.Model")
"""
The model that a queryset or a manager returns, for type checkers.

It can be any Django model.

See `django-stubs <https://github.com/typeddjango/django-stubs>`_ on custom querysets.
"""


class SmarterBaseQuerySetWithPermissions(QuerySet[_GenericTypeVar]):
    """
    A list of rows that only the platform's own operators may see or manage as a whole.

    It is the strictest form of Smarter's permission queries: a superuser gets every row, and anyone else gets none.
    That suits rows without an owner to compare the user with, such as UserProfiles: a member may not browse the
    platform's users.

    A resource that belongs to someone needs finer rules, which
    :class:`~smarter.apps.core.account.models.SmarterQuerySetWithPermissions` adds by overriding both methods. Rows of
    this class can still be reached with ``filter()`` and ``get()``, which check no permissions.

    See `Creating a manager with QuerySet methods
    <https://docs.djangoproject.com/en/6.0/topics/db/managers/#creating-a-manager-with-queryset-methods>`_ in Django's
    documentation, and `django-stubs <https://github.com/typeddjango/django-stubs>`_ on custom querysets.
    """

    def with_read_permission_for(self, user: User) -> "SmarterBaseQuerySetWithPermissions[_GenericTypeVar]":
        """
        Return every row for a superuser, and none for anyone else.

        :param user: The user, or an ``AnonymousUser``. None isn't accepted.
        :returns: The rows.
        """
        logger.debug(
            "called for user: %s",
            user,
        )
        if user.is_superuser:
            logger.debug(
                "user is superuser, returning all resources.",
            )
            return self.all()
        return self.none()

    def with_ownership_permission_for(self, user: User) -> "SmarterBaseQuerySetWithPermissions[_GenericTypeVar]":
        """
        Return every row for a superuser, and none for anyone else.

        :param user: The user. Any value that isn't a User gets no rows.
        :returns: The rows.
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

        if user.is_superuser:
            logger.debug(
                "user is superuser, returning all resources.",
            )
            return self.all()
        return self.none()


__all__ = [
    "SmarterBaseQuerySetWithPermissions",
]
