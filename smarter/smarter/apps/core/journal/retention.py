"""
How long the SAM journal keeps its entries, and the token charges of their requests.

An entry lives for ``smarter_settings.platform_journal_retention_months`` months (``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS``,
12 by default). The :class:`~smarter.apps.core.account.models.Charge` rows that carry an entry's key
(``Charge.journal_key``) live exactly as long: the usage reports of Providers and Proxies join the two, so neither is
kept without the other. A charge without a key, e.g. while the journal is off, is aggregated and deleted every hour,
as it always was. :func:`prune_journal` deletes both; Celery Beat runs it every day
(:func:`smarter.apps.core.journal.tasks.retention.prune_journal_entries`).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from dateutil.relativedelta import relativedelta
from django.apps import apps
from django.utils import timezone

from smarter.apps.core.journal.models import SAMJournal
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


@dataclass
class JournalPruneResult:
    """What :func:`prune_journal` deleted."""

    cutoff: datetime
    entries: int = 0
    charges: int = 0


def retention_cutoff(now: Optional[datetime] = None) -> datetime:
    """
    The oldest time that the journal keeps: now, less the retention's months.

    :param now: The time to count back from, by default now.
    :returns: The cutoff. Entries and charges created before it are deleted.
    """
    if now is None:
        now = timezone.now()
    months = smarter_settings.platform_journal_retention_months
    retval = now - relativedelta(months=months)
    return retval


def prune_journal(now: Optional[datetime] = None) -> JournalPruneResult:
    """
    Delete the journal entries older than the retention, and the charges of their requests.

    :param now: The time to count back from, by default now.
    :returns: What was deleted.
    """
    # the account app imports the journal, so its Charge model is looked up by name.
    charge_model = apps.get_model("account", "Charge")
    cutoff = retention_cutoff(now)
    result = JournalPruneResult(cutoff=cutoff)
    expired_entries = SAMJournal.objects.filter(created_at__lt=cutoff)
    result.entries, _ = expired_entries.delete()
    expired_charges = charge_model.objects.filter(journal_key__isnull=False, created_at__lt=cutoff)
    result.charges, _ = expired_charges.delete()
    logger.info("deleted %s journal entries and %s charges created before %s", result.entries, result.charges, cutoff)
    return result


__all__ = ["JournalPruneResult", "prune_journal", "retention_cutoff"]
