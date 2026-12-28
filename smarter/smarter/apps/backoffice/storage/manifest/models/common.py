"""
Pydantic models shared by the Database and FileStore manifests.

They define the lifecycle, which every manifest must specify, and the read-only status that reports the state, size and
scheduled deletion of the stored data.
"""

import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from smarter.apps.backoffice.storage.const import MIN_UNUSED_DAYS
from smarter.apps.core.manifest.models import AbstractSAMStatusBase
from smarter.lib.manifest.exceptions import SAMValidationError


class SAMStorageLifecycle(BaseModel):
    """
    The lifecycle of the stored data, which determines when Smarter deletes it.

    There is no default, so that the retention of data is always a deliberate decision by the app's author. The owner is
    notified by email 30 days and 7 days before a deletion, and a final backup is retained for 30 days after it.
    """

    model_config = ConfigDict(extra="forbid")

    deleteAfterDaysUnused: Optional[int] = Field(
        default=None,
        ge=MIN_UNUSED_DAYS,
        description=(
            f"Delete the data after this many days in which nobody used it, at least {MIN_UNUSED_DAYS}. Each use "
            "starts the count again. Example: 180."
        ),
    )
    deleteOn: Optional[datetime.date] = Field(
        default=None, description="Delete the data on this date, e.g. when a course ends. Example: 2027-06-30."
    )
    keepForever: Optional[bool] = Field(
        default=None, description="Set to true to keep the data until someone deletes the resource."
    )

    @model_validator(mode="after")
    def check_one_choice(self) -> "SAMStorageLifecycle":
        """
        Validate that the manifest specifies exactly one of the three lifecycle options.

        :returns: The lifecycle.
        :raises SAMValidationError: If it specifies none of them, or more than one.
        """
        choices = [self.deleteAfterDaysUnused is not None, self.deleteOn is not None, self.keepForever is True]
        if choices.count(True) != 1:
            raise SAMValidationError(
                "lifecycle must say when the data is deleted, with exactly one of deleteAfterDaysUnused, deleteOn "
                "and keepForever: true."
            )
        return self


class SAMStoredDataStatus(AbstractSAMStatusBase):
    """
    The status fields that Databases and FileStores have in common.

    Read only.
    """

    accountNumber: str = Field(description="The account number of the resource's owner. Read only.")
    username: str = Field(description="The username of the resource's owner. Read only.")
    state: str = Field(
        description=(
            "The state of the resource: pending, ready, failed, or deleted once its lifecycle has ended. Read " "only."
        )
    )
    stateReason: Optional[str] = Field(
        default=None, description="Why the resource can't be used, or empty if it can. Read only."
    )
    limitBytes: int = Field(description="The largest size that the data may reach, in bytes. Read only.")
    sizeBytes: int = Field(
        default=0, description="The size of the data when it was last measured, in bytes. Read only."
    )
    percentUsed: int = Field(default=0, description="sizeBytes as a percentage of limitBytes. Read only.")
    isFull: bool = Field(
        default=False,
        description="Whether the limit is reached, so that no data can be added until some is deleted. Read only.",
    )
    measuredAt: Optional[datetime.datetime] = Field(
        default=None, description="When the size of the data was last measured. Read only."
    )
    lastUsedAt: Optional[datetime.datetime] = Field(default=None, description="When the data was last used. Read only.")
    deletesOn: Optional[datetime.date] = Field(
        default=None,
        description="The date on which the lifecycle deletes the data, or empty if it never does. Read only.",
    )


__all__ = ["SAMStorageLifecycle", "SAMStoredDataStatus"]
