"""
Measure the apps' storage, and delete its data when its manifest says so (ADR-054).

- Every hour, each Database and FileStore is measured. One that is 80% full has its owner warned. A Database that is
  full is closed to new data until there is room: its data can still be read and deleted.
- Every day, the owner of data that will be deleted within 30 days is told, and told again 7 days before. Data is
  deleted only a week or more after the second email was sent. A final backup is kept for 30 days.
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
"""The models of stored data, by SAM kind."""

USE_IS_RECORDED_EVERY = datetime.timedelta(days=1)
"""How precisely the last use is recorded.

Data is kept for months, so a day is precise enough.
"""


def kind_of(stored: StoredData) -> str:
    """
    Return the SAM kind of stored data.

    :param stored: The Database or the FileStore.
    :returns: ``Database`` or ``FileStore``.
    """
    return type(stored).__name__


def update(stored: StoredData, **fields: object) -> None:
    """
    Change some of a resource's fields, and nothing else, whoever else changes it at the same time.

    :param stored: The Database or the FileStore.
    :param fields: The fields.
    """
    for name, value in fields.items():
        setattr(stored, name, value)
    type(stored).objects.filter(pk=stored.pk).update(**fields)
    invalidate_listview_cache(kind_of(stored))


def used_long_ago(now: datetime.datetime) -> Q:
    """
    Return the condition that a resource's last use was recorded over a day ago, or never.

    :param now: The time.
    :returns: The condition.
    """
    return Q(last_used_at__isnull=True) | Q(last_used_at__lt=now - USE_IS_RECORDED_EVERY)


def record_use(kind: str, pk: int) -> bool:
    """
    Record that a Database or a FileStore is in use, which starts the count of days without use again.

    :param kind: Its SAM kind.
    :param pk: Its id.
    :returns: True if it was recorded, False if it was already recorded today, or it is gone.
    """
    now = timezone.now()
    rows = STORED_DATA[kind].objects.filter(pk=pk).filter(used_long_ago(now))
    # a notice of deletion no longer applies: the next one is counted from this use.
    changed = rows.update(last_used_at=now)
    unused = STORED_DATA[kind].objects.filter(pk=pk, lifecycle=StoredData.LifecycleChoices.UNUSED)
    unused.exclude(notice_days=None).update(notice_days=None, notified_on=None)
    return bool(changed)


# -------------------------------------------------------------------------
# how full it is
# -------------------------------------------------------------------------
def open_or_close(stored: StoredData) -> None:
    """
    Close a Database that is full to new data, or open one that has room again.

    A FileStore needs neither: Smarter itself refuses a file that would not fit.

    :param stored: The resource, just measured.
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
    Tell the owner once that their storage is nearly full, and be ready to tell them again after there was room.

    :param stored: The resource, just measured.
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
    Record how much a resource holds, and act on it.

    :param stored: The resource.
    :param size: The bytes.
    """
    update(stored, size_bytes=size, measured_at=timezone.now())
    open_or_close(stored)
    warn(stored)


def measure_databases() -> int:
    """
    Measure every Database.

    :returns: How many were measured.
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
        # one database's trouble must not keep the others from being measured.
        # pylint: disable=broad-except
        except Exception:
            logger.error("could not act on the size of Database %s", database.pk, exc_info=True)
    return count


def measure_file_stores() -> int:
    """
    Measure every FileStore.

    :returns: How many were measured.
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
        # one file store's trouble must not keep the others from being measured.
        # pylint: disable=broad-except
        except Exception:
            logger.error("could not measure FileStore %s", file_store.pk, exc_info=True)
    return count


# -------------------------------------------------------------------------
# when it is deleted
# -------------------------------------------------------------------------
def notice_due(stored: StoredData, today: datetime.date) -> int:
    """
    Return which notice of its deletion a resource's owner should get now.

    :param stored: The resource.
    :param today: The date.
    :returns: 30, 7, or 0 for none.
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
    Whether the time has come to delete a resource's data.

    :param stored: The resource.
    :param today: The date.
    :returns: True if its owner had the final notice, a week ago or more, and its date has come.
    """
    deletes_on = stored.deletes_on
    return stored.notice_days == FINAL_NOTICE_DAYS and deletes_on is not None and deletes_on <= today


def give_notice(stored: StoredData, days: int, today: datetime.date) -> bool:
    """
    Email the owner that the data will be deleted, and record it only if the email was sent.

    :param stored: The resource.
    :param days: Which notice it is.
    :param today: The date.
    :returns: True if it was sent.
    """
    notice_days_before = stored.notice_days
    notified_on_before = stored.notified_on
    # set first, because the date that the email gives is never less than a week after a final notice.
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
    Give the notices of deletion that are due, and find the data whose time has come.

    :returns: The kind and id of each resource whose data is to be deleted now.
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
    Delete a resource's data, because its lifecycle has ended, and keep the resource itself.

    Applying its manifest again starts it anew, empty.

    :param kind: The resource's SAM kind.
    :param pk: Its id.
    :returns: True if the data was deleted, False if its time has not come, e.g. because it was used since.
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
    Forget the final backups that the private bucket has deleted by now.

    :returns: How many there were.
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
