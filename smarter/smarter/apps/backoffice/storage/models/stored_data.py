"""
The abstract base model of Database and FileStore (ADR-054).

:class:`StoredData` defines the fields that the two kinds share: the size limit and lifecycle that the manifest
specifies, and the status, size and usage that Smarter records.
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
    Abstract model for data that Smarter stores on behalf of an app, with a size limit and a lifecycle.

    Subclasses must implement :attr:`default_limit_mb`.
    """

    # pylint: disable=C0115
    class Meta:
        abstract = True

    class LifecycleChoices(models.TextChoices):
        """The conditions under which the data is deleted."""

        UNUSED = "unused", "After a time without use"
        """The data is deleted after ``unused_days`` days without use."""

        DATE = "date", "On a date"
        """The data is deleted on the date in ``delete_on``."""

        FOREVER = "forever", "Never"
        """The data is retained until the resource is deleted."""

    class StatusChoices(models.TextChoices):
        """The provisioning status of the storage."""

        PENDING = "pending", "Being created"
        """The storage has not been provisioned yet."""

        READY = "ready", "Ready"
        """The storage is available for use."""

        FAILED = "failed", "Could not be created"
        """The storage could not be provisioned, for the reason in ``status_reason``."""

        DELETED = "deleted", "Data deleted"
        """The lifecycle has ended, and the data was deleted."""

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
    """The names of the fields that describe the storage itself.

    Smarter maintains these fields, whereas the others are set by the manifest. They are read-only in the Django admin,
    and are reset when a resource is cloned.
    """

    @property
    def default_limit_mb(self) -> int:
        """The platform's default size limit, in megabytes, which applies if ``limit_mb`` is not set."""
        raise NotImplementedError

    @property
    def limit_bytes(self) -> int:
        """The effective size limit, in bytes."""
        megabytes = self.limit_mb or self.default_limit_mb
        return megabytes * MEGABYTE

    @property
    def percent_used(self) -> int:
        """The size at the last measurement, as a percentage of the limit, rounded down."""
        return self.size_bytes * 100 // self.limit_bytes

    @property
    def is_ready(self) -> bool:
        """Whether the storage is available for use."""
        return self.status == self.StatusChoices.READY

    @property
    def deletes_on(self) -> Optional[datetime.date]:
        """
        The date on which the data is scheduled to be deleted.

        The value is None if the data is kept forever, or has already been deleted.

        For data that is deleted after a period of inactivity, each recorded use postpones the date. The owner is
        guaranteed a minimum notice period, so once the final notice has been sent, the date is at least
        :data:`~smarter.apps.backoffice.storage.const.FINAL_NOTICE_DAYS` days after it.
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
        """Reset :attr:`STORAGE_FIELDS` to their defaults, as for a resource whose storage has not been provisioned."""
        for name in self.STORAGE_FIELDS:
            field = self._meta.get_field(name)
            setattr(self, name, field.get_default())  # type: ignore[union-attr]

    def save(self, *args, **kwargs):
        """
        Save the resource.

        The storage fields of a new instance are reset first, so that a clone never refers to the storage of the
        original.
        """
        if self.pk is None:
            self.forget_storage()
        super().save(*args, **kwargs)


__all__ = ["StoredData"]
