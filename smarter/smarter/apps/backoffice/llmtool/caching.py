# pylint: disable=W0613,W0212
"""
Caches the plugins that a user owns, or that are shared with them.

Each kind of list has a function that returns it, and one that clears it:

- the user's own: :func:`get_cached_plugins_owned_by_user_profile`;
- those that others share with the user: :func:`get_cached_plugins_shared_with_user_profile`;
- both: :func:`get_cached_plugins_available_to_user_profile`.

They are querysets of :class:`~smarter.apps.backoffice.llmtool.models.PluginMeta`, cached with ``@cache_results`` by the
user profile's id. The web console's plugin list clears all three, with
:func:`invalidate_all_cached_plugins_for_user_profile`, when a plugin is cloned, renamed or deleted there.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models.user_profile import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import PluginMeta

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


@cache_results()
def _get_cached_plugins_owned_by_user_profile(user_profile_id: int) -> models.QuerySet[PluginMeta]:
    """
    Return the plugins that a user owns, cached by the user profile's id.

    :param user_profile_id: The user profile's id.
    :returns: The PluginMetas.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = PluginMeta.objects.owned_by(user_profile.user)  # type: ignore
    return retval


def get_cached_plugins_owned_by_user_profile(user_profile: UserProfile) -> models.QuerySet[PluginMeta]:
    """
    Return the plugins that a user owns, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The PluginMetas, until :func:`invalidate_cached_plugins_owned_by_user_profile` is called, or the cache
        expires.

    .. code-block:: python

        for plugin_meta in get_cached_plugins_owned_by_user_profile(user_profile):
            print(plugin_meta.name)
    """

    return _get_cached_plugins_owned_by_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_plugins_owned_by_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached PluginMetas owned by a UserProfile.

    The next call to :func:`get_cached_plugins_owned_by_user_profile` queries the database.

    :param user_profile: The user profile whose cached PluginMetas are invalidated.
    """
    _get_cached_plugins_owned_by_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_plugins_shared_with_user_profile(user_profile_id: int) -> models.QuerySet[PluginMeta]:
    """
    Return the plugins that others share with a user, cached by the user profile's id.

    :param user_profile_id: The user profile's id.
    :returns: The PluginMetas.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = PluginMeta.objects.shared_with(user_profile.user)  # type: ignore
    return retval


def get_cached_plugins_shared_with_user_profile(user_profile: UserProfile) -> models.QuerySet[PluginMeta]:
    """
    Return the plugins that others share with a user, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The PluginMetas, until :func:`invalidate_cached_plugins_shared_with_user_profile` is called, or the cache
        expires.

    .. code-block:: python

        for plugin_meta in get_cached_plugins_shared_with_user_profile(user_profile):
            print(plugin_meta.name)
    """

    return _get_cached_plugins_shared_with_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_plugins_shared_with_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached PluginMetas shared with a UserProfile.

    The next call to :func:`get_cached_plugins_shared_with_user_profile` queries the database.

    :param user_profile: The user profile whose cached PluginMetas are invalidated.
    """
    _get_cached_plugins_shared_with_user_profile.invalidate(user_profile.id)  # type: ignore


@cache_results()
def _get_cached_plugins_available_to_user_profile(user_profile_id) -> models.QuerySet[PluginMeta]:
    """
    Return the plugins that a user can read: their own, and those shared with them, cached by the user profile's id.

    :param user_profile_id: The user profile's id.
    :returns: The PluginMetas.
    """
    user_profile = UserProfile.objects.get(id=user_profile_id)  # type: ignore
    retval = PluginMeta.objects.with_read_permission_for(user_profile.user)  # type: ignore
    return retval


def get_cached_plugins_available_to_user_profile(user_profile: UserProfile) -> models.QuerySet[PluginMeta]:
    """
    Return the plugins that a user can read: their own, and those shared with them, from the cache if they are there.

    :param user_profile: The user's profile.
    :returns: The PluginMetas, until :func:`invalidate_cached_plugins_available_to_user_profile` is called, or the cache
        expires.

    .. code-block:: python

        for plugin_meta in get_cached_plugins_available_to_user_profile(user_profile):
            print(plugin_meta.name)
    """

    return _get_cached_plugins_available_to_user_profile(user_profile.id)  # type: ignore


def invalidate_cached_plugins_available_to_user_profile(user_profile: UserProfile) -> None:
    """
    Invalidate the cached PluginMetas available to a UserProfile.

    The next call to :func:`get_cached_plugins_available_to_user_profile` queries the database.

    :param user_profile: The user profile whose cached PluginMetas are invalidated.
    """
    _get_cached_plugins_available_to_user_profile.invalidate(user_profile.id)  # type: ignore


def invalidate_all_cached_plugins_for_user_profile(user_profile: UserProfile) -> None:
    """
    Clear every cached list of a user's plugins: owned, shared and available.

    :param user_profile: The user's profile.
    """
    invalidate_cached_plugins_owned_by_user_profile(user_profile=user_profile)
    invalidate_cached_plugins_shared_with_user_profile(user_profile=user_profile)
    invalidate_cached_plugins_available_to_user_profile(user_profile=user_profile)
