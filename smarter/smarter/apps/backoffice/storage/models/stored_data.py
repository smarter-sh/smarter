"""
What a Database and a FileStore have in common: a limit, a lifecycle, and what was last measured (ADR-054).

:class:`StoredData` is abstract, so it has no table of its own.
"""

import datetime
from typing import Optional

from django.db import models
from django.utils import timezone

from smarter.apps.backoffice.storage.const import (
    FINAL_NOTICE_DAYS,
    MEGABYTE,
)
from smarter.apps.core.account.models import MetaDataWithOwnershipModel


class StoredData(MetaDataWithOwnershipModel):
    """
    Data that Smarter keeps for an app, with a limit and an end date that its manifest states.

    A subclass says what the default limit is (:attr:`default_limit_mb`).
    """

    # pylint: disable=C0115
    class Meta:
        abstract = True

    class LifecycleChoices(models.TextChoices):
        """When the data is deleted."""

        UNUSED = "unused", "After a time without use"
        DATE = "date", "On a date"
        FOREVER = "forever", "Never"

    class StatusChoices(models.TextChoices):
        """Whether the storage can be used."""

        PENDING = "pending", "Being created"
        READY = "ready", "Ready"
        FAILED = "failed", "Could not be created"
        DELETED = "deleted", "Data deleted"

    status = models.CharField(
        max_length=16,
        choices=StatusChoices.choices,
        default=StatusChoices.PENDING,
        help_text="Whether the storage can be used.",
    )
    status_reason = models.TextField(blank=True, default="", help_text="Why the storage can't be used, if it can't.")
    limit_mb = models.PositiveIntegerField(
        null=True, blank=True, help_text="How many megabytes it may hold, or empty for the platform's default."
    )
    lifecycle = models.CharField(
        max_length=16, choices=LifecycleChoices.choices, help_text="When the data is deleted. The manifest must say."
    )
    unused_days = models.PositiveIntegerField(
        null=True, blank=True, help_text="After how many days without use the data is deleted."
    )
    delete_on = models.DateField(null=True, blank=True, help_text="The date on which the data is deleted.")
    size_bytes = models.PositiveBigIntegerField(default=0, help_text="How much it held when it was last measured.")
    measured_at = models.DateTimeField(null=True, blank=True, help_text="When it was last measured.")
    last_used_at = models.DateTimeField(null=True, blank=True, help_text="When an app or a person last used it.")
    is_full = models.BooleanField(
        default=False, help_text="Whether it takes no more data, because it reached its limit."
    )
    warned_at = models.DateTimeField(
        null=True, blank=True, help_text="When its owner was told that it is nearly full, or empty if it isn't."
    )
    notice_days = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="The last notice of the deletion that its owner got: 30 or 7 days before it."
    )
    notified_on = models.DateField(null=True, blank=True, help_text="When its owner got that notice.")
    data_deleted_at = models.DateTimeField(null=True, blank=True, help_text="When its data was deleted.")
    final_backup = models.CharField(
        max_length=255, blank=True, default="", help_text="Where the private bucket holds the deleted data's backup."
    )

    STORAGE_FIELDS: tuple[str, ...] = (
        "status",
        "status_reason",
        "size_bytes",
        "measured_at",
        "last_used_at",
        "is_full",
        "warned_at",
        "notice_days",
        "notified_on",
        "data_deleted_at",
        "final_backup",
    )
    """The fields that describe the stored data itself, rather than what the manifest asks for."""

    @property
    def default_limit_mb(self) -> int:
        """The platform's default limit, in megabytes."""
        raise NotImplementedError

    @property
    def limit_bytes(self) -> int:
        """How many bytes it may hold."""
        megabytes = self.limit_mb or self.default_limit_mb
        return megabytes * MEGABYTE

    @property
    def percent_used(self) -> int:
        """How full it was when it was last measured, in percent of its limit."""
        return self.size_bytes * 100 // self.limit_bytes

    @property
    def is_ready(self) -> bool:
        """Whether an app can use it."""
        return self.status == self.StatusChoices.READY

    @property
    def deletes_on(self) -> Optional[datetime.date]:
        """
        The date on which the data is deleted, as things stand, or None if it is kept forever or is deleted already.

        Data that is deleted after a time without use gets a later date with each use. The owner always has a week's
        notice, so the date is never less than :data:`~smarter.apps.backoffice.storage.const.FINAL_NOTICE_DAYS`
        after the final one.
        """
        if self.status == self.StatusChoices.DELETED:
            return None
        if self.lifecycle == self.LifecycleChoices.DATE:
            planned = self.delete_on
        elif self.lifecycle == self.LifecycleChoices.UNUSED and self.unused_days:
            last_used = self.last_used_at or self.created_at or timezone.now()
            planned = last_used.date() + datetime.timedelta(days=self.unused_days)
        else:
            planned = None
        if planned is None:
            return None
        if self.notice_days == FINAL_NOTICE_DAYS and self.notified_on:
            earliest = self.notified_on + datetime.timedelta(days=FINAL_NOTICE_DAYS)
            return max(planned, earliest)
        return planned

    def forget_storage(self) -> None:
        """Set the fields that describe the stored data back to those of a resource whose storage doesn't exist yet."""
        for name in self.STORAGE_FIELDS:
            field = self._meta.get_field(name)
            setattr(self, name, field.get_default())  # type: ignore[union-attr]

    def save(self, *args, **kwargs):
        """
        Save the resource.

        A new one, a clone included, never takes over the storage that another one's fields describe.
        """
        if self.pk is None:
            self.forget_storage()
        super().save(*args, **kwargs)


__all__ = ["StoredData"]
