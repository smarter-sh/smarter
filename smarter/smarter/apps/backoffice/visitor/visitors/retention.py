"""
Retention: deleting the profiles of visitors who stopped coming back.

An LLMClient's manifest sets ``spec.config.profile.retentionDays``, 90 days unless it says otherwise. Every day, Celery
Beat runs :func:`smarter.apps.backoffice.visitor.tasks.profiles.purge_visitor_profiles`, which calls
:func:`purge_expired_visitors`: for each LLMClient that has visitors, it deletes those whose ``last_seen_at`` is older
than the LLMClient's retention period, with their preferences and the facts that it remembers about them, and drops their sessions' cached copies first.

:func:`retention_days` reads the period, and falls back to the default for an LLMClient that no longer keeps profiles,
so that turning profiles off doesn't keep the existing ones forever. An LLMClient that remembers facts without keeping
profiles uses the default too.
"""

from datetime import timedelta

from django.utils import timezone

from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.profile import (
    DEFAULT_RETENTION_DAYS,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .sessions import invalidate_cached_sessions

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def retention_days(llmclient: LLMClient) -> int:
    """
    Return how many days after a visitor's last visit the LLMClient keeps their profile.

    :param llmclient: The LLMClient.
    :returns: Its ``spec.config.profile.retentionDays``, or the default for one that no longer keeps profiles.
    """
    settings = llmclient.profile_settings()
    if settings is None:
        return DEFAULT_RETENTION_DAYS
    return settings.retentionDays


def purge_expired_visitors() -> int:
    """
    Delete the visitors, and their profiles, whose last visit is older than their LLMClient's retention period.

    :returns: How many visitors were deleted.
    """
    now = timezone.now()
    deleted = 0
    llmclient_ids = Visitor.objects.values_list("llmclient_id", flat=True).distinct()
    for llmclient in LLMClient.objects.filter(pk__in=list(llmclient_ids)):
        cutoff = now - timedelta(days=retention_days(llmclient))
        expired = Visitor.objects.filter(llmclient=llmclient, last_seen_at__lt=cutoff)
        count = expired.count()
        if count == 0:
            continue
        invalidate_cached_sessions(expired)
        expired.delete()
        deleted += count
        logger.info("llmclient %s: deleted %s expired visitors", llmclient.pk, count)
    return deleted


__all__ = [
    "retention_days",
    "purge_expired_visitors",
]
