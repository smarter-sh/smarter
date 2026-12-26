"""Smarter API Manifest - Database.status."""

import datetime
import os
from typing import ClassVar, Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.backoffice.storage.manifest.models.common import SAMStoredDataStatus

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMDatabaseStatusScript(BaseModel):
    """
    A numbered SQL script that defines or changes the structure of the database.

    Read only.
    """

    model_config = ConfigDict(extra="forbid")

    number: int = Field(description="Its place in the order in which the scripts run. Read only.")
    name: str = Field(description="What it does. Read only.")
    status: str = Field(description="proposed, approved, running, done or failed. Read only.")
    error: Optional[str] = Field(default=None, description="Why it failed. Read only.")
    finishedAt: Optional[datetime.datetime] = Field(default=None, description="When it finished. Read only.")


class SAMDatabaseStatus(SAMStoredDataStatus):
    """
    Smarter API Database Manifest - Status class.

    Read only. It includes the name of the Secret that holds the owner's password, but never a password itself.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    databaseName: Optional[str] = Field(default=None, description="The database's name on its server. Read only.")
    hostname: Optional[str] = Field(default=None, description="The database's server. Read only.")
    port: Optional[int] = Field(default=None, description="The server's port. Read only.")
    ownerUsername: Optional[str] = Field(
        default=None, description="Your own login, which may do anything in this database. Read only."
    )
    ownerPasswordSecret: Optional[str] = Field(
        default=None, description="The name of the Secret that holds your login's password. Read only."
    )
    connection: Optional[str] = Field(
        default=None, description="The SqlConnection that your SqlPlugins name to use the database. Read only."
    )
    scripts: list[SAMDatabaseStatusScript] = Field(
        default_factory=list, description="The SQL scripts that changed the database, in order. Read only."
    )
