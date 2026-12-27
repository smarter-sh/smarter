"""
Retention of charges: deleting the charges of journaled requests together with their journal entries.

The journal app deletes its old entries every day (:mod:`smarter.apps.core.journal.retention`). A usage report joins an
entry with its charges, so neither is useful without the other. The journal app can't import this app, and therefore
calls :func:`delete_journaled_charges` as a platform service (:mod:`smarter.apps.core.platform.services`).
"""

from datetime import datetime

from smarter.apps.core.account.models import Charge


def delete_journaled_charges(cutoff: datetime) -> int:
    """
    Delete the charges of journaled requests that were created before a time.

    A charge without a journal entry is kept. It is deleted separately, once it is included in the hourly totals.

    :param cutoff: The time. Charges that were created at or after it are kept.
    :returns: The number of charges that were deleted.
    """
    expired_charges = Charge.objects.filter(journal_key__isnull=False, created_at__lt=cutoff)
    retval, _ = expired_charges.delete()
    return retval


__all__ = ["delete_journaled_charges"]
