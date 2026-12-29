# pylint: disable=W0613,W0212
"""
Cached lists of a user's Vectorsearches, and their invalidation.

There are three lists per user profile: the Vectorsearches that the user owns, those that are shared with them, and
those that they may read, which are both. The list api clears them after it clones, renames or deletes a Vectorsearch.
The Redis entries expire after the default timeout of ``cache_results``.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Vectorsearch

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.VECTORSEARCH_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_vectorsearchs_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[Vectorsearch]:
    """
    Return the Vectorsearches that a user owns, cached by the id of the user's profile.

    :param user_profile_id: The id of the user's profile.
    :returns: The Vectorsearches.
    :raises UserProfile.DoesNotExist: If there is no such profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Vectorsearch.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_vectorsearchs_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[Vectorsearch]:
    """
    Return the Vectorsearches that a user owns, from the cache if they are in it.

    .. code-block:: python

        for vectorsearch in get_cached_vectorsearchs_owned_by_user_profile(user_profile):
            print(vectorsearch.name)

    :param user_profile: The user's profile.
    :returns: The Vectorsearches that the user owns, in every account that they belong to.
    :raises UserProfile.DoesNotExist: If the profile was deleted.
    """

    return _get_cached_vectorsearchs_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_vectorsearchs_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached list of the Vectorsearches that a user owns.

    The next call of :func:`get_cached_vectorsearchs_owned_by_user_profile` reads them from the database.

    :param user_profile: The user's profile.
    """
    _get_cached_vectorsearchs_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_vectorsearchs_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[Vectorsearch]:
    """
    Return the Vectorsearches that are shared with a user, cached by the id of the user's profile.

    :param user_profile_id: The id of the user's profile.
    :returns: The Vectorsearches.
    :raises UserProfile.DoesNotExist: If there is no such profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Vectorsearch.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_vectorsearchs_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[Vectorsearch]:
    """
    Return the Vectorsearches that are shared with a user, from the cache if they are in it.

    .. code-block:: python

        for vectorsearch in get_cached_vectorsearchs_shared_with_user_profile(user_profile):
            print(vectorsearch.name)

    :param user_profile: The user's profile.
    :returns: The Vectorsearches that the user may read, but doesn't own.
    :raises UserProfile.DoesNotExist: If the profile was deleted.
    """

    return _get_cached_vectorsearchs_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_vectorsearchs_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached list of the Vectorsearches that are shared with a user.

    The next call of :func:`get_cached_vectorsearchs_shared_with_user_profile` reads them from the database.

    :param user_profile: The user's profile.
    """
    _get_cached_vectorsearchs_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_vectorsearchs_available_to_user_profile(user_profile_id) -> models.QuerySet[Vectorsearch]:
    """
    Return the Vectorsearches that a user may read, cached by the id of the user's profile.

    :param user_profile_id: The id of the user's profile.
    :returns: The Vectorsearches.
    :raises UserProfile.DoesNotExist: If there is no such profile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Vectorsearch.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_vectorsearchs_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[Vectorsearch]:
    """
    Return the Vectorsearches that a user may read, from the cache if they are in it.

    .. code-block:: python

        for vectorsearch in get_cached_vectorsearchs_available_to_user_profile(user_profile):
            print(vectorsearch.name)

    :param user_profile: The user's profile.
    :returns: The Vectorsearches that the user may read.
    :raises UserProfile.DoesNotExist: If the profile was deleted.
    """

    return _get_cached_vectorsearchs_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_vectorsearchs_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached list of the Vectorsearches that a user may read.

    The next call of :func:`get_cached_vectorsearchs_available_to_user_profile` reads them from the database.

    :param user_profile: The user's profile.
    """
    _get_cached_vectorsearchs_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_vectorsearchs_for_user_profile(user_profile: UserProfile) -> None:
    """
    Clear all three cached lists of a user's Vectorsearches: owned, shared and available.

    Call it after a change to any Vectorsearch that the user may read.

    :param user_profile: The user's profile.
    """
    invalidate_cached_vectorsearchs_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_vectorsearchs_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_vectorsearchs_available_to_user_profile(user_profile=user_profile)
