# pylint: disable=W0613,W0212
"""
Cached lookups of the Orchestrators that a user owns, that are shared with them, and both together.

Each lookup has a function that reads it and a function that clears it, and
:func:`invalidate_all_cached_orchestrators_for_user_profile` clears all three, after an Orchestrator of the user
changed:

.. code-block:: python

    orchestrators = get_cached_orchestrators_available_to_user_profile(user_profile)
    names = [orchestrator.name for orchestrator in orchestrators]

The cache is keyed by the user profile's id, for the default time of ``@cache_results``.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Orchestrator

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_orchestrators_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[Orchestrator]:
    """
    Return the Orchestrators that a user owns, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The Orchestrators.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Orchestrator.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_orchestrators_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[Orchestrator]:
    """
    Return the Orchestrators that a user owns, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The Orchestrators.
    """

    return _get_cached_orchestrators_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_orchestrators_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached lookup of the Orchestrators that a user owns.

    The next :func:`get_cached_orchestrators_owned_by_user_profile` call queries the database.

    :param user_profile: The user's profile.
    """
    _get_cached_orchestrators_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_orchestrators_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[Orchestrator]:
    """
    Return the Orchestrators that are shared with a user, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The Orchestrators.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Orchestrator.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_orchestrators_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[Orchestrator]:
    """
    Return the Orchestrators that are shared with a user, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The Orchestrators.
    """

    return _get_cached_orchestrators_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_orchestrators_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached lookup of the Orchestrators that are shared with a user.

    The next :func:`get_cached_orchestrators_shared_with_user_profile` call queries the database.

    :param user_profile: The user's profile.
    """
    _get_cached_orchestrators_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_orchestrators_available_to_user_profile(user_profile_id) -> models.QuerySet[Orchestrator]:
    """
    Return the Orchestrators that a user may read, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The Orchestrators.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Orchestrator.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_orchestrators_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[Orchestrator]:
    """
    Return the Orchestrators that a user may read, from the cache if they are there.

    They are those that the user owns, and those that are shared with them.

    :param user_profile: The user's profile.
    :returns: The Orchestrators.
    """

    return _get_cached_orchestrators_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_orchestrators_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached lookup of the Orchestrators that a user may read.

    The next :func:`get_cached_orchestrators_available_to_user_profile` call queries the database.

    :param user_profile: The user's profile.
    """
    _get_cached_orchestrators_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_orchestrators_for_user_profile(user_profile: UserProfile) -> None:
    """
    Clear every cached lookup of a user's Orchestrators: owned, shared and available.

    Call it after an Orchestrator of the user was cloned, renamed, changed or deleted.

    :param user_profile: The user's profile.
    """
    invalidate_cached_orchestrators_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_orchestrators_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_orchestrators_available_to_user_profile(user_profile=user_profile)
