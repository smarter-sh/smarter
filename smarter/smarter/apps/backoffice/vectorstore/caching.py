# pylint: disable=W0613,W0212
"""
Cached querysets of the vectorstores that a user owns, those shared with them, and those that they may read.

The public functions take a UserProfile, and cache their results by its id. The receivers of ``VectorstoreMeta``'s
``post_save`` and ``post_delete`` signals, and the views and the broker that change a vectorstore, invalidate its
owner's entries. Another user's entries expire with the cache.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import VectorstoreMeta

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.VECTORSTORE_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_vectorstores_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[VectorstoreMeta]:
    """
    Return the vectorstores owned by a user, cached by the UserProfile's id.

    :param user_profile_id: The UserProfile's primary key.
    :returns: The vectorstores.
    :raises UserProfile.DoesNotExist: If there is no such UserProfile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)
    return VectorstoreMeta.objects.owned_by(user_profile.user)  # type: ignore


@cache_results()
def _get_cached_vectorstores_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[VectorstoreMeta]:
    """
    Return the vectorstores shared with a user, cached by the UserProfile's id.

    :param user_profile_id: The UserProfile's primary key.
    :returns: The vectorstores.
    :raises UserProfile.DoesNotExist: If there is no such UserProfile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)
    return VectorstoreMeta.objects.shared_with(user_profile.user)  # type: ignore


@cache_results()
def _get_cached_vectorstores_available_to_user_profile(user_profile_id: int) -> models.QuerySet[VectorstoreMeta]:
    """
    Return the vectorstores that a user may read, cached by the UserProfile's id.

    :param user_profile_id: The UserProfile's primary key.
    :returns: The vectorstores.
    :raises UserProfile.DoesNotExist: If there is no such UserProfile.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)
    return VectorstoreMeta.objects.with_read_permission_for(user_profile.user)  # type: ignore


def get_cached_vectorstores_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[VectorstoreMeta]:
    """
    Return the vectorstores owned by a user, from the cache if possible.

    :param user_profile: The user's UserProfile.
    :returns: The vectorstores owned by the user.
    """
    return _get_cached_vectorstores_owned_by_user_profile(user_profile.id)  # type: ignore


def get_cached_vectorstores_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[VectorstoreMeta]:
    """
    Return the vectorstores shared with a user, from the cache if possible.

    :param user_profile: The user's UserProfile.
    :returns: The vectorstores that the user may read, but doesn't own.
    """
    return _get_cached_vectorstores_shared_with_user_profile(user_profile.id)  # type: ignore


def get_cached_vectorstores_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[VectorstoreMeta]:
    """
    Return the vectorstores that a user may read, from the cache if possible.

    :param user_profile: The user's UserProfile.
    :returns: The vectorstores that the user may read: their own, and those shared with them.
    """
    return _get_cached_vectorstores_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_all_cached_vectorstores_for_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate every cached queryset of a user's vectorstores.

    :param user_profile: The user's UserProfile.
    """
    _get_cached_vectorstores_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore
    _get_cached_vectorstores_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore
    _get_cached_vectorstores_available_to_user_profile.invalidate(user_profile.id)  # type: ignore
    logger.debug(
        "invalidated the vectorstores of user profile %s",
        user_profile.pk,
    )


__all__ = [
    "get_cached_vectorstores_available_to_user_profile",
    "get_cached_vectorstores_owned_by_user_profile",
    "get_cached_vectorstores_shared_with_user_profile",
    "invalidate_all_cached_vectorstores_for_user_profile",
]
