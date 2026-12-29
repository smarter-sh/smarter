"""The read-only ``status`` section of a Database manifest."""

import datetime
import os
from typing import ClassVar, Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.backoffice.storage.manifest.models.common import SAMStoredDataStatus

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMDatabaseStatusScript(BaseModel):
    """
    A numbered SQL script that defines or changes the structure of the database.

    Read only.
    """

    model_config = ConfigDict(extra="forbid")

    number: int = Field(description="The position of the script in the order in which the scripts run. Read only.")
    name: str = Field(description="The name of the script, which says what it changes. Read only.")
    status: str = Field(description="The state of the script: proposed, approved, running, done or failed. Read only.")
    error: Optional[str] = Field(
        default=None, description="The error with which the script failed, if it did. Read only."
    )
    finishedAt: Optional[datetime.datetime] = Field(default=None, description="When the script finished. Read only.")


class SAMDatabaseStatus(SAMStoredDataStatus):
    """
    The state, size and address of a Database.

    Read only. It includes the name of the Secret that holds the owner's password, but never a password itself.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    databaseName: Optional[str] = Field(default=None, description="The name of the database on its server. Read only.")
    hostname: Optional[str] = Field(default=None, description="The hostname of the database server. Read only.")
    port: Optional[int] = Field(default=None, description="The port of the database server. Read only.")
    ownerUsername: Optional[str] = Field(
        default=None,
        description="The username of the owner's own login, which has every privilege on this database. Read only.",
    )
    ownerPasswordSecret: Optional[str] = Field(
        default=None, description="The name of the Secret that holds the password of the owner's login. Read only."
    )
    connection: Optional[str] = Field(
        default=None, description="The name of the SqlConnection through which SqlPlugins use the database. Read only."
    )
    scripts: list[SAMDatabaseStatusScript] = Field(
        default_factory=list, description="The SQL scripts that changed the database, in order. Read only."
    )
