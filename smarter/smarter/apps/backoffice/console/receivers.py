# pylint: disable=W0613
"""
Clears the console's caches when a user's resources change.

The brokers send :data:`~smarter.apps.core.account.signals.cache_invalidate` after a manifest is applied or a resource
is deleted. Without this receiver, the dashboard's counts would stay at their old values until the cache expires.
"""

from django.dispatch import receiver

from smarter.apps.core.account.signals import cache_invalidate
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


@receiver(cache_invalidate)
def cache_invalidation_receiver(sender, *args, **kwargs):
    """
    Clear the caches of the user whose resources changed.

    See :func:`~smarter.apps.backoffice.console.context_processors.cache_invalidations`.

    :param sender: The class that sent the signal.
    :param args: Unused.
    :param kwargs: The signal's arguments, of which ``user_profile`` is the user's profile.
    """
    from .context_processors import cache_invalidations

    user_profile = kwargs.get("user_profile")
    logger.debug(
        "received cache_invalidate from %s for user profile %s",
        getattr(sender, "__name__", sender),
        user_profile.id if user_profile else None,
    )
    cache_invalidations(user_profile=user_profile)
