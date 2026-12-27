# pylint: disable=W0613,W0212
"""
Caching: the Secrets of a user profile, without a database query each time.

The module caches three collections per user profile: the Secrets that the user **owns**, the ones that are **shared**
with the user, and all that are **available** to the user, i.e. both. For each, one function returns the collection,
and another invalidates it. :func:`invalidate_all_cached_secrets_for_user_profile` invalidates all three.

"Shared" has a narrow meaning for a Secret, because only those who may manage a Secret may read it
(:class:`~smarter.apps.core.secret.models.SecretQuerySet`). The shared Secrets of a user who is not an administrator
are therefore an empty collection.

**Invalidation**

The clone, rename and delete actions of the web console's Secret list invalidate the collections of the user who
performs the action (:mod:`smarter.apps.core.secret.views.listview.api`). Saving a Secret in any other way does not,
so its collections may be outdated until the cache entries expire. Code that must see the current state queries
``Secret.objects`` instead.

The cached objects contain only the encrypted values.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Secret

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.SECRET_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_secrets_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[Secret]:
    """
    Query the Secrets that a user owns, and cache the result by the id of the user profile.

    :param user_profile_id: The id of the user profile.
    :returns: The Secrets that the profile's user owns, in any account.
    :raises UserProfile.DoesNotExist: If the user profile does not exist.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Secret.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_secrets_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[Secret]:
    """
    Return the Secrets that a user owns, from the cache if possible.

    :param user_profile: The user profile.
    :returns: The Secrets that the profile's user owns, in any account.
        :func:`invalidate_cached_secrets_owned_by_user_profile` invalidates them.
    """

    return _get_cached_secrets_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_secrets_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached Secrets that a user owns, so that the next call queries the database.

    :param user_profile: The user profile, as passed to :func:`get_cached_secrets_owned_by_user_profile`.
    """
    _get_cached_secrets_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_secrets_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[Secret]:
    """
    Query the Secrets that are shared with a user, and cache the result by the id of the user profile.

    :param user_profile_id: The id of the user profile.
    :returns: The Secrets that the profile's user may read, but does not own.
    :raises UserProfile.DoesNotExist: If the user profile does not exist.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Secret.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_secrets_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[Secret]:
    """
    Return the Secrets that are shared with a user, from the cache if possible.

    :param user_profile: The user profile.
    :returns: The Secrets that the profile's user may read, but does not own. The result is empty unless the user is a
        superuser or administers an account. :func:`invalidate_cached_secrets_shared_with_user_profile` invalidates
        them.
    """

    return _get_cached_secrets_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_secrets_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached Secrets that are shared with a user, so that the next call queries the database.

    :param user_profile: The user profile, as passed to :func:`get_cached_secrets_shared_with_user_profile`.
    """
    _get_cached_secrets_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_secrets_available_to_user_profile(user_profile_id) -> models.QuerySet[Secret]:
    """
    Query the Secrets that a user may read, and cache the result by the id of the user profile.

    :param user_profile_id: The id of the user profile.
    :returns: The Secrets that the profile's user may read, both owned and shared.
    :raises UserProfile.DoesNotExist: If the user profile does not exist.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = Secret.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_secrets_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[Secret]:
    """
    Return the Secrets that a user may read, both owned and shared, from the cache if possible.

    :param user_profile: The user profile.
    :returns: The Secrets. :func:`invalidate_cached_secrets_available_to_user_profile` invalidates them.
    """

    return _get_cached_secrets_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_secrets_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached Secrets that a user may read, so that the next call queries the database.

    :param user_profile: The user profile, as passed to :func:`get_cached_secrets_available_to_user_profile`.
    """
    _get_cached_secrets_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_secrets_for_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate all three cached collections of a user profile: its owned, shared and available Secrets.

    Call it after a change to one of the user's Secrets, which can affect each of the collections. The collections of
    other users, e.g. of the account's administrators, are not invalidated.

    :param user_profile: The user profile.
    """
    invalidate_cached_secrets_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_secrets_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_secrets_available_to_user_profile(user_profile=user_profile)
