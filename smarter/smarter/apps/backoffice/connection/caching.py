# pylint: disable=W0613,W0212
"""
Cached lookups of a user's connections, and their invalidation.

The lookups answer three questions about a user: which connections they own, which are shared with them, and which they
may read, i.e. both together. Each has a function that returns the connections, and one that discards the cached result:

- :func:`get_cached_connections_owned_by_user_profile` and :func:`invalidate_cached_connections_owned_by_user_profile`
- :func:`get_cached_connections_shared_with_user_profile` and
  :func:`invalidate_cached_connections_shared_with_user_profile`
- :func:`get_cached_connections_available_to_user_profile` and
  :func:`invalidate_cached_connections_available_to_user_profile`

:func:`invalidate_all_cached_connections_for_user_profile` discards all three. The web console calls it when a user
clones, renames or deletes a connection.

The results are :class:`~smarter.apps.backoffice.connection.models.ConnectionBase` rows, which have a connection's
metadata and kind but not its settings. The private functions do the caching, because a cache key must be a plain value:
they take the UserProfile's id rather than the instance.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import ConnectionBase

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.CONNECTION_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_connections_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[ConnectionBase]:
    """
    Return the connections that a user owns, from the cache if possible.

    :param user_profile_id: The id of the UserProfile, which is the cache key.
    :returns: The connections.
    :raises UserProfile.DoesNotExist: If there is no UserProfile with this id.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = ConnectionBase.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_connections_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[ConnectionBase]:
    """
    Return the connections that a user owns, from the cache if possible.

    .. code-block:: python

        for connection in get_cached_connections_owned_by_user_profile(user_profile):
            print(connection.kind, connection.name)

    :param user_profile: The user's UserProfile.
    :returns: The connections, as ``ConnectionBase`` rows.
    """

    return _get_cached_connections_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_connections_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Discard the cached result of :func:`get_cached_connections_owned_by_user_profile` for a user.

    :param user_profile: The user's UserProfile.
    """
    _get_cached_connections_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_connections_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[ConnectionBase]:
    """
    Return the connections that a user may read but doesn't own, from the cache if possible.

    :param user_profile_id: The id of the UserProfile, which is the cache key.
    :returns: The connections.
    :raises UserProfile.DoesNotExist: If there is no UserProfile with this id.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = ConnectionBase.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_connections_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[ConnectionBase]:
    """
    Return the connections that a user may read but doesn't own, from the cache if possible.

    :param user_profile: The user's UserProfile.
    :returns: The connections, as ``ConnectionBase`` rows.
    """

    return _get_cached_connections_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_connections_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Discard the cached result of :func:`get_cached_connections_shared_with_user_profile` for a user.

    :param user_profile: The user's UserProfile.
    """
    _get_cached_connections_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_connections_available_to_user_profile(user_profile_id) -> models.QuerySet[ConnectionBase]:
    """
    Return all the connections that a user may read, from the cache if possible.

    :param user_profile_id: The id of the UserProfile, which is the cache key.
    :returns: The connections.
    :raises UserProfile.DoesNotExist: If there is no UserProfile with this id.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = ConnectionBase.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_connections_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[ConnectionBase]:
    """
    Return all the connections that a user may read, their own and those shared with them, from the cache if possible.

    :param user_profile: The user's UserProfile.
    :returns: The connections, as ``ConnectionBase`` rows.
    """

    return _get_cached_connections_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_connections_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Discard the cached result of :func:`get_cached_connections_available_to_user_profile` for a user.

    :param user_profile: The user's UserProfile.
    """
    _get_cached_connections_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_connections_for_user_profile(user_profile: UserProfile) -> None:
    """
    Discard every cached list of a user's connections: owned, shared and available.

    Call it after a change to one of the user's connections. It affects this user only: the cached lists of the people
    with whom the connection is shared remain until they expire.

    :param user_profile: The user's UserProfile.
    """
    invalidate_cached_connections_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_connections_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_connections_available_to_user_profile(user_profile=user_profile)
