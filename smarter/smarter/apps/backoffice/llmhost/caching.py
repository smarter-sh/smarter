# pylint: disable=W0613,W0212
"""
Cached lookups of the LLMHosts, and the LLMHostComputes, that a user owns, that are shared with them, and both together.

Each lookup has a function that reads it and a function that clears it.
:func:`invalidate_all_cached_llmhosts_for_user_profile` clears the three lookups of LLMHosts, and
:func:`invalidate_all_cached_llmhost_computes_for_user_profile` those of LLMHostComputes, after one of the user's
changed:

.. code-block:: python

    llmhosts = get_cached_llmhosts_available_to_user_profile(user_profile)
    names = [llmhost.name for llmhost in llmhosts]

The cache is keyed by the user profile's id, for the default time of ``@cache_results``.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import LLMHost, LLMHostCompute

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.LLM_HOST_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_llmhosts_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[LLMHost]:
    """
    Return the LLMHosts that a user owns, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The LLMHosts.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMHost.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_llmhosts_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[LLMHost]:
    """
    Return the LLMHosts that a user owns, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The LLMHosts.
    """

    return _get_cached_llmhosts_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmhosts_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached LLMHosts that the given UserProfile owns.

    :param user_profile: The user profile whose cache entry to invalidate.
    """
    _get_cached_llmhosts_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_llmhosts_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[LLMHost]:
    """
    Return the LLMHosts that are shared with a user, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The LLMHosts.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMHost.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_llmhosts_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[LLMHost]:
    """
    Return the LLMHosts that are shared with a user, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The LLMHosts.
    """

    return _get_cached_llmhosts_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmhosts_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached LLMHosts shared with the given UserProfile.

    :param user_profile: The user profile whose cache entry to invalidate.
    """
    _get_cached_llmhosts_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_llmhosts_available_to_user_profile(user_profile_id) -> models.QuerySet[LLMHost]:
    """
    Return the LLMHosts that a user may read, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The LLMHosts.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMHost.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_llmhosts_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[LLMHost]:
    """
    Return the LLMHosts that a user may read, their own and shared ones, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The LLMHosts.
    """

    return _get_cached_llmhosts_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmhosts_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached LLMHosts available to the given UserProfile.

    :param user_profile: The user profile whose cache entry to invalidate.
    """
    _get_cached_llmhosts_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_llmhosts_for_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the three cached lookups of a user's LLMHosts.

    The other users with whom a changed one is shared keep their cached lookups until those expire.

    :param user_profile: The user's profile.
    """
    invalidate_cached_llmhosts_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_llmhosts_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_llmhosts_available_to_user_profile(user_profile=user_profile)


# ------------------------------------------------------------------------------
# LLMHostCompute
# ------------------------------------------------------------------------------


@cache_results()
def _get_cached_llmhost_computes_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[LLMHostCompute]:
    """
    Return the LLMHostComputes that a user owns, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The LLMHostComputes.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMHostCompute.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_llmhost_computes_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[LLMHostCompute]:
    """
    Return the LLMHostComputes that a user owns, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The LLMHostComputes.
    """
    return _get_cached_llmhost_computes_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmhost_computes_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached LLMHostComputes that the given UserProfile owns.

    :param user_profile: The user profile whose cache entry to invalidate.
    """
    _get_cached_llmhost_computes_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_llmhost_computes_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[LLMHostCompute]:
    """
    Return the LLMHostComputes that are shared with a user, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The LLMHostComputes.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMHostCompute.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_llmhost_computes_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[LLMHostCompute]:
    """
    Return the LLMHostComputes that are shared with a user, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The LLMHostComputes.
    """
    return _get_cached_llmhost_computes_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmhost_computes_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached LLMHostComputes shared with the given UserProfile.

    :param user_profile: The user profile whose cache entry to invalidate.
    """
    _get_cached_llmhost_computes_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_llmhost_computes_available_to_user_profile(user_profile_id) -> models.QuerySet[LLMHostCompute]:
    """
    Return the LLMHostComputes that a user may read, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The LLMHostComputes.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMHostCompute.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_llmhost_computes_available_to_user_profile(
    user_profile: UserProfile,
) -> models.QuerySet[LLMHostCompute]:
    """
    Return the LLMHostComputes that a user may read, their own and shared ones, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The LLMHostComputes.
    """
    return _get_cached_llmhost_computes_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmhost_computes_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached LLMHostComputes available to the given UserProfile.

    :param user_profile: The user profile whose cache entry to invalidate.
    """
    _get_cached_llmhost_computes_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_llmhost_computes_for_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the three cached lookups of a user's LLMHostComputes.

    The other users with whom a changed one is shared keep their cached lookups until those expire.

    :param user_profile: The user's profile.
    """
    invalidate_cached_llmhost_computes_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_llmhost_computes_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_llmhost_computes_available_to_user_profile(user_profile=user_profile)
