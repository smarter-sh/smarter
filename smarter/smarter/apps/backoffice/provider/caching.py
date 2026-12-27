# pylint: disable=W0613,W0212
"""
Cached queries of the Providers that a user owns, that others share with them, and that they may read.

The lists of Providers in the web console and in the api are read far more often than a Provider changes, so each query
is cached for each user profile, with :func:`cache_results.cache_results`. There are three pairs of functions, one that
reads a query and one that discards its cached result:

- :func:`get_cached_providers_owned_by_user_profile` and :func:`invalidate_cached_providers_owned_by_user_profile`;
- :func:`get_cached_providers_shared_with_user_profile` and
  :func:`invalidate_cached_providers_shared_with_user_profile`;
- :func:`get_cached_providers_available_to_user_profile` and
  :func:`invalidate_cached_providers_available_to_user_profile`, for both the owned and the shared.

:func:`invalidate_all_cached_providers_for_user_profile` discards all three. Call it after a change to a Provider, as
the console's Provider list does.

Each public function takes a :class:`~smarter.apps.core.account.models.user_profile.UserProfile` and passes its id to a
private function, which is the one that is cached: the arguments of a cached function are its cache key, so they must be
plain values. The lookups of one Provider by its name are in :mod:`smarter.apps.backoffice.provider.models`.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Provider

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PROVIDER_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_providers_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[Provider]:
    """
    Return the Providers that a user profile owns, cached by the profile's id.

    :param user_profile_id: The user profile's id.
    :returns: The Providers.
    :raises UserProfile.DoesNotExist: If there is no such user profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Provider.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_providers_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[Provider]:
    """
    Return the Providers that a user profile owns, from the cache if they are in it.

    .. code-block:: python

        for provider in get_cached_providers_owned_by_user_profile(user_profile):
            print(provider.name)

    :param user_profile: The user profile.
    :returns: The Providers.
    """

    return _get_cached_providers_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_providers_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Discard the cached result of :func:`get_cached_providers_owned_by_user_profile` for a user profile.

    :param user_profile: The user profile.
    """
    _get_cached_providers_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_providers_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[Provider]:
    """
    Return the Providers that others share with a user profile, cached by the profile's id.

    :param user_profile_id: The user profile's id.
    :returns: The Providers.
    :raises UserProfile.DoesNotExist: If there is no such user profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Provider.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_providers_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[Provider]:
    """
    Return the Providers that others share with a user profile, from the cache if they are in it.

    :param user_profile: The user profile.
    :returns: The Providers.
    """

    return _get_cached_providers_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_providers_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Discard the cached result of :func:`get_cached_providers_shared_with_user_profile` for a user profile.

    :param user_profile: The user profile.
    """
    _get_cached_providers_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_providers_available_to_user_profile(user_profile_id) -> models.QuerySet[Provider]:
    """
    Return the Providers that a user profile may read, its own and those shared with it, cached by the profile's id.

    :param user_profile_id: The user profile's id.
    :returns: The Providers.
    :raises UserProfile.DoesNotExist: If there is no such user profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Provider.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_providers_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[Provider]:
    """
    Return the Providers that a user profile may read, its own and those shared with it, from the cache if possible.

    :param user_profile: The user profile.
    :returns: The Providers.
    """

    return _get_cached_providers_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_providers_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Discard the cached result of :func:`get_cached_providers_available_to_user_profile` for a user profile.

    :param user_profile: The user profile.
    """
    _get_cached_providers_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_providers_for_user_profile(user_profile: UserProfile) -> None:
    """
    Discard every cached result of this module for a user profile: the owned, the shared and the available Providers.

    Call it after a change to a Provider that the user profile may read, e.g. when it is renamed or deleted, so that the
    next read comes from the database.

    :param user_profile: The user profile.
    """
    invalidate_cached_providers_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_providers_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_providers_available_to_user_profile(user_profile=user_profile)
