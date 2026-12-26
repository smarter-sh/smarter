"""
Retention: how long the journal keeps its entries, and how the old ones are deleted.

An organization keeps its audit records for as long as its policy or the law demands, and not longer, because they
contain what people wrote. The entries also occupy space in the database. Each platform therefore has a retention, in
months: ``smarter_settings.platform_journal_retention_months``, which an operator sets with
``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS``. The default is 12.

**What it provides**

- :func:`prune_journal` deletes what is older than the retention, and returns a :class:`JournalPruneResult`.
- :func:`retention_cutoff` returns the time before which entries are deleted. The usage reports use it too, so that they
  don't start on a day whose entries may be gone.

**How it works**

For example, on 1 May 2026, with a retention of 12 months:

1. Celery Beat sends the daily task :func:`~smarter.apps.core.journal.tasks.retention.prune_journal_entries`, which
   calls :func:`prune_journal`.
2. The cutoff is 1 May 2025, at the same time of day. The entries that were created before it are deleted.
3. The charges (:class:`~smarter.apps.core.account.models.Charge`) from before the cutoff that belong to a journal entry
   are deleted too. The usage reports join the two, so neither is useful without the other.

A charge without an entry, e.g. one that was created while the journal was off, is not deleted here. It is deleted
within hours, as soon as it has been added to the hourly totals. The totals are kept, so an organization still knows
what it spent after the details are gone.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from dateutil.relativedelta import relativedelta
from django.apps import apps
from django.utils import timezone

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import SAMJournal

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


@dataclass
class JournalPruneResult:
    """
    What one run of the journal's daily cleanup deleted.

    :func:`prune_journal` returns it. The Celery task that runs the cleanup reports the number of entries as its own
    result, and the tests compare the numbers with what they created.

    **Fields**

    - ``cutoff``: the time that separated old from new. Everything that was deleted was created before it.
    - ``entries``: the number of journal entries that were deleted.
    - ``charges``: the number of charges that were deleted because they belonged to a journaled request.
    """

    cutoff: datetime
    entries: int = 0
    charges: int = 0


def retention_cutoff(now: Optional[datetime] = None) -> datetime:
    """
    Return the time before which journal entries and their charges are deleted.

    :param now: The time from which to count back the months of the retention. The default is the current time.
    :returns: The cutoff.
    """
    if now is None:
        now = timezone.now()
    months = smarter_settings.platform_journal_retention_months
    retval = now - relativedelta(months=months)
    return retval


def prune_journal(now: Optional[datetime] = None) -> JournalPruneResult:
    """
    Delete the journal entries that are older than the retention, and the charges of journaled requests that are.

    :param now: The time from which to count back. The default is the current time.
    :returns: The cutoff, and how many rows of each were deleted.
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
