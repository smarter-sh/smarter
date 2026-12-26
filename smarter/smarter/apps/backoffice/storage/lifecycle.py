"""
Enforce the size limits and the lifecycles of Databases and FileStores (ADR-054).

Two periodic Celery tasks drive this module:

- Every hour, the size of each Database and FileStore is measured. The owner is warned when utilization reaches 80% of
  the limit. A Database that reaches its limit is closed to new data until enough data has been deleted, or its limit is
  raised. In the meantime, its data can still be read and deleted.
- Every day, the owners of data that is scheduled for deletion are notified, 30 days and 7 days in advance. Data is
  deleted no sooner than 7 days after the final notice was sent, and a final backup is retained for 30 days.
"""

import datetime
from typing import Union

from django.db.models import Q
from django.utils import timezone

from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib import logging
from smarter.lib.django.listview_cache import invalidate_listview_cache

from . import databases, files, notices, server
from .const import (
    FINAL_BACKUP_DAYS,
    FINAL_NOTICE_DAYS,
    FIRST_NOTICE_DAYS,
    WARNING_PERCENT,
)
from .models import Database, FileStore, StoredData

logger = logging.getSmarterLogger(__name__)

STORED_DATA: dict[str, type[Union[Database, FileStore]]] = {"Database": Database, "FileStore": FileStore}
"""The Django model of each kind of stored data, keyed by SAM kind."""

USE_IS_RECORDED_EVERY = datetime.timedelta(days=1)
"""The minimum interval between updates of ``last_used_at``.

Retention periods are measured in months, so a resolution of one day is sufficient, and avoids a database write for each
use.
"""


def kind_of(stored: StoredData) -> str:
    """
    Return the SAM kind of a resource.

    :param stored: The Database or FileStore.
    :returns: ``Database`` or ``FileStore``.
    """
    return type(stored).__name__


def update(stored: StoredData, **fields: object) -> None:
    """
    Update individual fields of a resource, and invalidate the cached list views of its kind.

    Only the given fields are written, so that concurrent changes to other fields are not overwritten.

    :param stored: The Database or FileStore, which is also updated in memory.
    :param fields: The new values, keyed by field name.
    """
    for name, value in fields.items():
        setattr(stored, name, value)
    type(stored).objects.filter(pk=stored.pk).update(**fields)
    invalidate_listview_cache(kind_of(stored))


def used_long_ago(now: datetime.datetime) -> Q:
    """
    Return a filter for the resources whose ``last_used_at`` is due to be updated.

    :param now: The current time.
    :returns: A condition that matches resources whose last use was recorded more than :data:`USE_IS_RECORDED_EVERY`
        ago, or never.
    """
    return Q(last_used_at__isnull=True) | Q(last_used_at__lt=now - USE_IS_RECORDED_EVERY)


def record_use(kind: str, pk: int) -> bool:
    """
    Record that a Database or FileStore is in use, which restarts its inactivity period.

    If the resource is deleted after a period of inactivity, any deletion notices that were sent are also cleared,
    because they no longer apply.

    :param kind: The SAM kind of the resource.
    :param pk: The primary key of the resource.
    :returns: True if ``last_used_at`` was updated, or False if it was already updated within the past day, or the
        resource no longer exists.
    """
    now = timezone.now()
    rows = STORED_DATA[kind].objects.filter(pk=pk).filter(used_long_ago(now))
    # clear any deletion notices, because the inactivity period restarts from this use.
    changed = rows.update(last_used_at=now)
    unused = STORED_DATA[kind].objects.filter(pk=pk, lifecycle=StoredData.LifecycleChoices.UNUSED)
    unused.exclude(notice_days=None).update(notice_days=None, notified_on=None)
    return bool(changed)


# -------------------------------------------------------------------------
# size limits
# -------------------------------------------------------------------------
def open_or_close(stored: StoredData) -> None:
    """
    Update whether a resource is full, based on its latest measurement.

    A Database that has reached its limit is closed to new data, and one that has fallen below its limit is reopened. A
    FileStore requires neither, because Smarter rejects a file that would exceed the limit. The owner is notified when a
    resource becomes full.

    :param stored: The resource, which has just been measured.
    """
    is_full = stored.size_bytes >= stored.limit_bytes
    if is_full == stored.is_full:
        return
    if isinstance(stored, Database) and stored.database_name:
        if is_full:
            server.close_database(stored.database_name)
        else:
            server.open_database(stored.database_name)
    update(stored, is_full=is_full)
    if is_full:
        notices.send(stored, lambda: notices.full(stored))


def warn(stored: StoredData) -> None:
    """
    Warn the owner that their storage is nearly full.

    The warning is sent once. It is reset when utilization falls below
    :data:`~smarter.apps.backoffice.storage.const.WARNING_PERCENT`, so that the owner is warned again if it rises later.

    :param stored: The resource, which has just been measured.
    """
    if stored.percent_used < WARNING_PERCENT:
        if stored.warned_at is not None:
            update(stored, warned_at=None)
        return
    if stored.warned_at is not None or stored.is_full:
        return
    if notices.send(stored, lambda: notices.nearly_full(stored)):
        update(stored, warned_at=timezone.now())


def record_size(stored: StoredData, size: int) -> None:
    """
    Record the measured size of a resource, then enforce its limit and warn its owner as necessary.

    :param stored: The resource.
    :param size: The measured size, in bytes.
    """
    update(stored, size_bytes=size, measured_at=timezone.now())
    open_or_close(stored)
    warn(stored)


def measure_databases() -> int:
    """
    Measure every Database that is ready, and enforce its limit.

    An error in processing one Database is logged, and does not affect the others.

    :returns: The number of Databases that were measured.
    """
    rows = list(Database.objects.filter(status=StoredData.StatusChoices.READY).select_related("user_profile__user"))
    if not rows:
        return 0
    sizes = server.database_sizes()
    count = 0
    for database in rows:
        size = sizes.get(str(database.database_name))
        if size is None:
            logger.error("Database %s is ready, but its server doesn't have it", database.pk)
            continue
        try:
            record_size(database, size)
            count += 1
        # an error in one database must not prevent the others from being measured.
        # pylint: disable=broad-except
        except Exception:
            logger.error("could not act on the size of Database %s", database.pk, exc_info=True)
    return count


def measure_file_stores() -> int:
    """
    Measure every FileStore that is ready, and update whether it is full.

    An error in processing one FileStore is logged, and does not affect the others. Nothing is measured if private
    object storage is not available.

    :returns: The number of FileStores that were measured.
    """
    rows = list(FileStore.objects.filter(status=StoredData.StatusChoices.READY).select_related("user_profile__user"))
    if not rows or not infrastructure.storage.ready:
        return 0
    count = 0
    for file_store in rows:
        try:
            size = files.folder_size(str(file_store.folder))
            record_size(file_store, size)
            count += 1
        # an error in one file store must not prevent the others from being measured.
        # pylint: disable=broad-except
        except Exception:
            logger.error("could not measure FileStore %s", file_store.pk, exc_info=True)
    return count


# -------------------------------------------------------------------------
# deletion
# -------------------------------------------------------------------------
def notice_due(stored: StoredData, today: datetime.date) -> int:
    """
    Return which deletion notice, if any, is due to be sent to the owner of a resource.

    :param stored: The resource.
    :param today: The current date.
    :returns: The notice, identified by its number of days before the deletion: 30, 7, or 0 if none is due.
    """
    deletes_on = stored.deletes_on
    if deletes_on is None:
        return 0
    days_left = (deletes_on - today).days
    if days_left <= FINAL_NOTICE_DAYS and stored.notice_days != FINAL_NOTICE_DAYS:
        return FINAL_NOTICE_DAYS
    if days_left <= FIRST_NOTICE_DAYS and stored.notice_days is None:
        return FIRST_NOTICE_DAYS
    return 0


def is_due(stored: StoredData, today: datetime.date) -> bool:
    """
    Return whether the data of a resource is due for deletion.

    :param stored: The resource.
    :param today: The current date.
    :returns: True if the final notice was sent at least 7 days ago, and the deletion date has been reached.
    """
    deletes_on = stored.deletes_on
    return stored.notice_days == FINAL_NOTICE_DAYS and deletes_on is not None and deletes_on <= today


def give_notice(stored: StoredData, days: int, today: datetime.date) -> bool:
    """
    Notify the owner of a resource, by email, that its data is scheduled for deletion.

    The notice is recorded only if the email is sent, so a failed notice is attempted again on the next run.

    :param stored: The resource.
    :param days: Which notice to send, identified by its number of days before the deletion: 30 or 7.
    :param today: The current date.
    :returns: True if the email was sent.
    """
    notice_days_before = stored.notice_days
    notified_on_before = stored.notified_on
    # set these before writing the email, because stored.deletes_on depends on the date of the final notice.
    stored.notice_days = days
    stored.notified_on = today
    if not notices.send(stored, lambda: notices.deletion_ahead(stored)):
        stored.notice_days = notice_days_before
        stored.notified_on = notified_on_before
        return False
    update(stored, notice_days=days, notified_on=today)
    return True


def check_lifecycles() -> list[tuple[str, int]]:
    """
    Send the deletion notices that are due, and find the resources whose data is due for deletion.

    :returns: The SAM kind and primary key of each resource whose data is due for deletion.
    """
    today = timezone.now().date()
    due = []
    for kind, model in STORED_DATA.items():
        rows = model.objects.filter(status=StoredData.StatusChoices.READY)
        rows = rows.exclude(lifecycle=StoredData.LifecycleChoices.FOREVER).select_related("user_profile__user")
        for stored in rows:
            days = notice_due(stored, today)
            if days:
                give_notice(stored, days, today)
            elif is_due(stored, today):
                due.append((kind, stored.pk))
    return due


def delete_data(kind: str, pk: int) -> bool:
    """
    Delete the data of a resource whose lifecycle has ended, and retain the resource itself.

    A final backup is taken first, and the owner is notified afterwards. Applying the resource's manifest again
    provisions new, empty storage.

    :param kind: The SAM kind of the resource.
    :param pk: The primary key of the resource.
    :returns: True if the data was deleted, or False if the resource no longer exists, is not ready, or is not due for
        deletion, e.g. because it has since been used.
    """
    stored = STORED_DATA[kind].objects.select_related("user_profile__user").filter(pk=pk).first()
    if stored is None or not stored.is_ready or not is_due(stored, timezone.now().date()):
        return False
    if isinstance(stored, Database):
        final_backup = databases.remove(str(stored.database_name))
    else:
        final_backup = files.remove(str(stored.folder))
    update(
        stored,
        status=StoredData.StatusChoices.DELETED,
        status_reason="Its data was deleted, as its lifecycle asked. Apply its manifest again to start it anew.",
        data_deleted_at=timezone.now(),
        final_backup=final_backup,
        size_bytes=0,
        is_full=False,
        warned_at=None,
    )
    notices.send(stored, lambda: notices.deleted(stored))
    logger.info("deleted the data of %s %s", kind, pk)
    return True


def forget_final_backups() -> int:
    """
    Clear the references to final backups whose retention period has expired.

    The backups themselves are deleted by the private bucket's lifecycle rule.

    :returns: The number of references that were cleared.
    """
    before = timezone.now() - datetime.timedelta(days=FINAL_BACKUP_DAYS)
    count = 0
    for model in STORED_DATA.values():
        rows = model.objects.filter(data_deleted_at__lt=before).exclude(final_backup="")
        count += rows.update(final_backup="")
    return count


__all__ = [
    "STORED_DATA",
    "check_lifecycles",
    "delete_data",
    "forget_final_backups",
    "measure_databases",
    "measure_file_stores",
    "record_use",
]
