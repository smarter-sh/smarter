"""
The contract between the web console and the endpoints that are specific to a Database.

These Pydantic models define the request and response bodies for an owner's login credentials and for the Database's SQL
scripts (:mod:`smarter.apps.backoffice.storage.views.databases`).

``manage.py export_app_storage_schema`` writes their JSON Schema to ``app-storage.schema.json``, in the same directory
as this module. The console generates its TypeScript types from that file (``make app-storage-contract``). A test fails
if the committed schema is out of date.
"""

import datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import models_json_schema

from smarter.lib import json

from .models import DatabaseScript


class DatabaseLogin(BaseModel):
    """
    The owner's login credentials for a database, for use with a client such as MySQL Workbench or DBeaver.

    They are returned only to the Database's owner. They are never provided to an LLM, and never logged.
    """

    model_config = ConfigDict(extra="forbid")

    hostname: str
    port: int
    database: str
    username: str
    password: str = Field(repr=False)


class DatabaseScriptRow(BaseModel):
    """A numbered SQL script of a Database, which the owner reviews before approving it."""

    model_config = ConfigDict(extra="forbid")

    number: int
    name: str
    fileName: str = Field(description="Its file's name in the app's repository.")
    sql: str
    status: Literal["proposed", "approved", "running", "done", "failed"]
    error: str = Field(description="Why it failed, or empty.")
    approvedAt: Optional[datetime.datetime] = None
    finishedAt: Optional[datetime.datetime] = None

    @classmethod
    def from_model(cls, script: DatabaseScript) -> "DatabaseScriptRow":
        """
        Create a row from a DatabaseScript.

        :param script: The script.
        :returns: The row.
        """
        return cls(
            number=script.number,
            name=script.name,
            fileName=script.file_name,
            sql=script.sql,
            status=script.status,  # type: ignore[arg-type]
            error=script.error,
            approvedAt=script.approved_at,
            finishedAt=script.finished_at,
        )


class DatabaseScripts(BaseModel):
    """The SQL scripts of a Database, in execution order."""

    model_config = ConfigDict(extra="forbid")

    scripts: list[DatabaseScriptRow]


class DatabaseScriptApproval(BaseModel):
    """
    The request body that approves a script.

    It contains the SQL that the owner reviewed, so that the approval can be rejected if the script has changed since.
    """

    model_config = ConfigDict(extra="forbid")

    sql: str


SCHEMA_PATH = Path(__file__).parent / "app-storage.schema.json"
"""The path of the committed JSON Schema of this contract."""


def contract_schema_json() -> str:
    """
    Return the JSON Schema of the contract, in the exact format in which it is committed.

    :returns: The schema, as indented JSON with a trailing newline.
    """
    _, schema = models_json_schema(
        [
            (DatabaseLogin, "serialization"),
            (DatabaseScripts, "serialization"),
            (DatabaseScriptApproval, "validation"),
        ],
        title="Smarter App Storage",
    )
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


__all__ = [
    "SCHEMA_PATH",
    "DatabaseLogin",
    "DatabaseScriptApproval",
    "DatabaseScriptRow",
    "DatabaseScripts",
    "contract_schema_json",
]
