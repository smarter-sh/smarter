"""
Cache invalidation for API keys: how a change to a key takes effect at once.

Smarter caches a user's API keys, so that ``smarter get`` doesn't query the database each time. A cached copy is
misleading for a credential, though: someone who revokes a key must not see it listed as active. The cached copies are
therefore discarded whenever a key changes.

It happens in two places. The receivers in :mod:`smarter.apps.core.drf.receivers` do it each time that a key is saved or
deleted, whichever code did so. The views of the web console also call
:func:`invalidate_all_cached_authtokens_for_user_profile` after they have changed a key.

The cache itself is :func:`smarter.apps.core.drf.models.cached_auth_tokens`. Authentication doesn't use it: a request's
token is always checked in the database, so a revoked key stops working immediately.
"""

from smarter.apps.core.account.models.user_profile import UserProfile

from .models import invalidate_cached_auth_tokens


def invalidate_all_cached_authtokens_for_user_profile(user_profile: UserProfile) -> None:
    """
    Discard the cached lists of all of a user's API keys, for every profile of the user.

    A cached result for one key's name is not discarded here, but by the receivers, when that key is saved or deleted.

    :param user_profile: Any profile of the user whose keys changed.
    """
    invalidate_cached_auth_tokens(user_profile.user_id, names=())


__all__ = ["invalidate_all_cached_authtokens_for_user_profile"]
