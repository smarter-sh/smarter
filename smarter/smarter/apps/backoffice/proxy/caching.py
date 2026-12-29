# pylint: disable=W0613,W0212
"""
Cached lists of a user's Proxies, and their invalidation.

There are three lists per user profile: the Proxies that the user owns, those that are shared with them, and those that
they may read, which are both. The receivers of :mod:`smarter.apps.backoffice.proxy.receivers`, the broker and the list
api clear them when a Proxy changes. The Redis entries expire after the default timeout of ``cache_results``.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Proxy

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_proxies_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[Proxy]:
    """
    Return the Proxies that a user owns, cached by the id of the user's profile.

    :param user_profile_id: The id of the user's profile.
    :returns: The Proxies.
    :raises UserProfile.DoesNotExist: If there is no such profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Proxy.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_proxies_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[Proxy]:
    """
    Return the Proxies that a user owns, from the cache if they are in it.

    .. code-block:: python

        for proxy in get_cached_proxies_owned_by_user_profile(user_profile):
            print(proxy.name)

    :param user_profile: The user's profile.
    :returns: The Proxies.
    """

    return _get_cached_proxies_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_proxies_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Remove the Proxies that a user owns from the cache.

    The next call of :func:`get_cached_proxies_owned_by_user_profile` queries the database.

    :param user_profile: The user's profile.
    """
    _get_cached_proxies_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_proxies_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[Proxy]:
    """
    Return the Proxies that others share with a user, cached by the id of the user's profile.

    :param user_profile_id: The id of the user's profile.
    :returns: The Proxies.
    :raises UserProfile.DoesNotExist: If there is no such profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Proxy.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_proxies_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[Proxy]:
    """
    Return the Proxies that others share with a user, from the cache if they are in it.

    .. code-block:: python

        for proxy in get_cached_proxies_shared_with_user_profile(user_profile):
            print(proxy.name)

    :param user_profile: The user's profile.
    :returns: The Proxies.
    """

    return _get_cached_proxies_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_proxies_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Remove the Proxies that others share with a user from the cache.

    The next call of :func:`get_cached_proxies_shared_with_user_profile` queries the database.

    :param user_profile: The user's profile.
    """
    _get_cached_proxies_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_proxies_available_to_user_profile(user_profile_id) -> models.QuerySet[Proxy]:
    """
    Return the Proxies that a user may read, their own and those shared with them.

    :param user_profile_id: The id of the user's profile.
    :returns: The Proxies.
    :raises UserProfile.DoesNotExist: If there is no such profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Proxy.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_proxies_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[Proxy]:
    """
    Return the Proxies that a user may read, their own and those shared with them, from the cache if they are in it.

    .. code-block:: python

        for proxy in get_cached_proxies_available_to_user_profile(user_profile):
            print(proxy.name)

    :param user_profile: The user's profile.
    :returns: The Proxies.
    """

    return _get_cached_proxies_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_proxies_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Remove the Proxies that a user may read, their own and those shared with them from the cache.

    The next call of :func:`get_cached_proxies_available_to_user_profile` queries the database.

    :param user_profile: The user's profile.
    """
    _get_cached_proxies_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_proxies_for_user_profile(user_profile: UserProfile) -> None:
    """
    Remove the three lists of a user's Proxies from the cache.

    Call it after a change of a Proxy that the user owns or may read.

    :param user_profile: The user's profile.
    """
    invalidate_cached_proxies_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_proxies_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_proxies_available_to_user_profile(user_profile=user_profile)
