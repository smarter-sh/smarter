# pylint: disable=W0613,W0212
"""
Cached queries of the LLMClients of a user profile: those that the user owns, those shared with them, and both.

Each query has a function that returns its result, and one that clears it from the cache.
:func:`invalidate_all_cached_llmclients_for_user_profile` clears all three. The web console's LLMClient list calls it
after an LLMClient is cloned, renamed or deleted.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import LLMClient

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_llmclients_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[LLMClient]:
    """
    Query the LLMClients that a user owns.

    The result is cached.

    :param user_profile_id: The id of the user's profile, which is the cache key.
    :returns: The LLMClients.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMClient.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_llmclients_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[LLMClient]:
    """
    Return the LLMClients that a user owns, from the cache if available.

    :param user_profile: The user's profile. The LLMClients of the user's other profiles are included.
    :returns: The LLMClients.
    """

    return _get_cached_llmclients_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmclients_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached result of :func:`get_cached_llmclients_owned_by_user_profile`.

    :param user_profile: The user's profile.
    """
    _get_cached_llmclients_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_llmclients_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[LLMClient]:
    """
    Query the LLMClients that a user may read, but doesn't own.

    The result is cached.

    :param user_profile_id: The id of the user's profile, which is the cache key.
    :returns: The LLMClients.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMClient.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_llmclients_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[LLMClient]:
    """
    Return the LLMClients that a user may read, but doesn't own, from the cache if available.

    :param user_profile: The user's profile.
    :returns: The LLMClients.
    """

    return _get_cached_llmclients_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmclients_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached result of :func:`get_cached_llmclients_shared_with_user_profile`.

    :param user_profile: The user's profile.
    """
    _get_cached_llmclients_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_llmclients_available_to_user_profile(user_profile_id) -> models.QuerySet[LLMClient]:
    """
    Query the LLMClients that a user may read.

    The result is cached.

    :param user_profile_id: The id of the user's profile, which is the cache key.
    :returns: The LLMClients.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = LLMClient.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_llmclients_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[LLMClient]:
    """
    Return the LLMClients that a user may read, their own included, from the cache if available.

    :param user_profile: The user's profile.
    :returns: The LLMClients.
    """

    return _get_cached_llmclients_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_llmclients_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the cached result of :func:`get_cached_llmclients_available_to_user_profile`.

    :param user_profile: The user's profile.
    """
    _get_cached_llmclients_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_llmclients_for_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the three cached queries of a user profile, after one of the user's LLMClients changed.

    It doesn't clear the cached list of
    :meth:`LLMClient.get_cached_objects() <smarter.apps.frontoffice.llmclient.models.LLMClient.get_cached_objects>`.

    :param user_profile: The user's profile.
    """
    invalidate_cached_llmclients_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_llmclients_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_llmclients_available_to_user_profile(user_profile=user_profile)
