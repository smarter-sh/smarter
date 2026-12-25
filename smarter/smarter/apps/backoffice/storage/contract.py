"""
What the web console reads of a Database: its owner's login, and its scripts.

``manage.py export_app_storage_schema`` writes the models' JSON Schema to ``app-storage.schema.json``, beside this module,
from which the console generates its TypeScript types (``make app-storage-contract``). A test fails if the committed
schema is out of date.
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
    The person's own login to their database, for a client such as MySQL Workbench or DBeaver.

    Only the Database's owner gets it. It is never given to an LLM, and never logged.
    """

    model_config = ConfigDict(extra="forbid")

    hostname: str
    port: int
    database: str
    username: str
    password: str = Field(repr=False)


class DatabaseScriptRow(BaseModel):
    """One of a Database's numbered SQL scripts, which its owner reads before they approve it."""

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
        Return a script's row.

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
    """A Database's scripts, in the order in which they run."""

    model_config = ConfigDict(extra="forbid")

    scripts: list[DatabaseScriptRow]


class DatabaseScriptApproval(BaseModel):
    """The body of an approval: the statements that the person read."""

    model_config = ConfigDict(extra="forbid")

    sql: str


SCHEMA_PATH = Path(__file__).parent / "app-storage.schema.json"
"""The committed JSON Schema of this contract."""


def contract_schema_json() -> str:
    """
    Return the JSON Schema of the contract's models, as it is committed.

    :returns: The schema, as indented JSON that ends with a newline.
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
