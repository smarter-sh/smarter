# pylint: disable=W0613,W0212
"""
Cached lookups of the Guardrails that a user owns, that are shared with them, and both together.

Each lookup has a function that reads it and a function that clears it, and
:func:`invalidate_all_cached_guardrails_for_user_profile` clears all three, after a Guardrail of the user changed:

.. code-block:: python

    guardrails = get_cached_guardrails_available_to_user_profile(user_profile)
    names = [guardrail.name for guardrail in guardrails]

The cache is keyed by the user profile's id, for the default time of ``@cache_results``.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Guardrail

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_guardrails_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[Guardrail]:
    """
    Return the Guardrails that a user owns, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The Guardrails.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Guardrail.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_guardrails_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[Guardrail]:
    """
    Return the Guardrails that a user owns, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The Guardrails.
    """

    return _get_cached_guardrails_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_guardrails_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached queryset of Guardrails owned by the given UserProfile.

    :param user_profile: The user profile whose cache entry is invalidated.
    """
    _get_cached_guardrails_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_guardrails_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[Guardrail]:
    """
    Return the Guardrails that are shared with a user, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The Guardrails.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Guardrail.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_guardrails_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[Guardrail]:
    """
    Return the Guardrails that are shared with a user, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The Guardrails.
    """

    return _get_cached_guardrails_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_guardrails_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached queryset of Guardrails shared with the given UserProfile.

    :param user_profile: The user profile whose cache entry is invalidated.
    """
    _get_cached_guardrails_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_guardrails_available_to_user_profile(user_profile_id) -> models.QuerySet[Guardrail]:
    """
    Return the Guardrails that a user may read, cached by the id of their profile.

    :param user_profile_id: The profile's id.
    :returns: The Guardrails.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Guardrail.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_guardrails_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[Guardrail]:
    """
    Return the Guardrails that a user may read, their own and shared ones, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The Guardrails.
    """

    return _get_cached_guardrails_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_guardrails_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached queryset of Guardrails available to the given UserProfile.

    :param user_profile: The user profile whose cache entry is invalidated.
    """
    _get_cached_guardrails_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_guardrails_for_user_profile(user_profile: UserProfile) -> None:
    """
    Clear the three cached lookups of a user's Guardrails.

    The other users with whom a changed Guardrail is shared keep their cached lists until those expire.

    :param user_profile: The user's profile.
    """
    invalidate_cached_guardrails_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_guardrails_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_guardrails_available_to_user_profile(user_profile=user_profile)
