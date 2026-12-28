"""
The contract of the cli's usage reports: the JSON of their api, as Pydantic models.

The cli's reports are built by :mod:`smarter.apps.backoffice.api.reports` from the journal's entries of the cli's
commands, which Smarter records anyway: who sent each one, with which Smarter API key, the kind of resource and the
command, the resource that it acted on, and its HTTP status. There are two:

- a usage report (:class:`CliUsageReport`): the commands per day, week, month or year, who sent them, with which keys,
  how many failed and why, and which resources they changed;
- a history (:class:`CliHistoryPage`): the commands one by one, newest first, a page at a time.

The JSON is camelCase. ``manage.py export_cli_usage_schema`` writes the models' JSON Schema to
``cli-usage.schema.json``, beside this module, from which the web console generates its TypeScript types
(``make cli-usage-contract``). A test fails if the committed schema is out of date.

It imports nothing of Django, so that the schema can be generated from it alone.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field
from pydantic.json_schema import models_json_schema

from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.reports.contract import (
    NO_API_KEY,
    Granularity,
    UsageReportModel,
    UsageScope,
)
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "cli-usage.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("cli-usage.schema.json")
"""The ``$id`` of the committed JSON Schema."""

HISTORY_PAGE_SIZE = 50
"""The commands of a history page, by default."""

MAX_HISTORY_PAGE_SIZE = 200
"""The most commands that a history page may have."""

MAX_ROWS = 100
"""The most rows of the breakdowns that can be long: users, API keys, resources and failures."""

API_KEY_DESCRIPTION = f"Only the commands of the API key with this key id, or '{NO_API_KEY}' for those without one."
"""The description of the ``apiKey`` filter."""


class CliCommandCount(UsageReportModel):
    """The commands of one command name, e.g. ``apply``."""

    command: str = Field(..., description="The command, e.g. apply, get or prompt.")
    requests: int
    errors: int = Field(..., description="The commands that failed: a status of 400 or more.")


class CliUsageTotals(UsageReportModel):
    """What a set of commands adds up to."""

    requests: int = Field(default=0, description="The commands.")
    errors: int = Field(default=0, description="The commands that failed: a status of 400 or more.")
    users: int = Field(default=0, description="The users who sent any of them.")
    api_keys: int = Field(default=0, description="The Smarter API keys that sent any of them.")
    accounts: int = Field(default=0, description="The accounts of those users.")
    anonymous: int = Field(
        default=0, description="The commands that no user sent, e.g. example_manifest or version without a key."
    )


class CliUsagePeriod(CliUsageTotals):
    """The commands of one day, week, month or year."""

    start: date = Field(..., description="The period's first day.")
    end: date = Field(..., description="The period's last day.")
    new_users: int = Field(
        ...,
        description="The users whose first command, as far back as the journal goes, was in this period.",
    )
    commands: list[CliCommandCount] = Field(..., description="The period's commands, by name, the most first.")


class CliUsageCommand(CliCommandCount):
    """One command name over the report's range."""

    users: int = Field(..., description="The users who sent it.")


class CliUsageKind(UsageReportModel):
    """The commands about one kind of resource, e.g. LLMClient."""

    thing: str = Field(..., description="The kind of resource, e.g. LLMClient, or Prompt for the cli's prompts.")
    requests: int
    errors: int
    commands: list[CliCommandCount] = Field(..., description="Its commands, by name, the most first.")


class CliUsageUser(UsageReportModel):
    """One user's commands over the report's range."""

    user_profile_id: Optional[int] = Field(..., description="The user's profile id, or null for anonymous commands.")
    username: str = Field(..., description="The user's username, or '(anonymous)'.")
    requests: int
    errors: int
    first_used_at: Optional[datetime] = Field(
        ..., description="When the user sent their first command, as far back as the journal goes."
    )
    last_used_at: Optional[datetime] = Field(..., description="When the user sent their last command, in the range.")


class CliUsageApiKey(UsageReportModel):
    """One Smarter API key's commands over the report's range."""

    key_id: Optional[str] = Field(..., description="The key's public identifier, or null for commands without a key.")
    name: str = Field(..., description="The key's name, or empty for commands without a key, or a deleted key.")
    requests: int
    errors: int
    last_used_at: Optional[datetime] = Field(..., description="When the key sent its last command, in the range.")


class CliUsageAccount(UsageReportModel):
    """One account's commands over the report's range."""

    account_id: Optional[int] = Field(..., description="The account's id, or null for anonymous commands.")
    account_number: str
    name: str = Field(..., description="The account's company name.")
    requests: int
    errors: int
    users: int = Field(..., description="Its users who sent any of them.")


class CliUsageStatus(UsageReportModel):
    """The failed commands of one HTTP status."""

    status: int
    requests: int


class CliUsageFailure(UsageReportModel):
    """The failed commands of one kind of resource, command and HTTP status."""

    thing: str
    command: str
    status: int
    requests: int


class CliUsageResource(UsageReportModel):
    """One resource that commands acted on, e.g. the LLMClient that an ``apply`` changed."""

    kind: str = Field(..., description="The resource's kind, as its record locator names it, e.g. llmclient.")
    id: Optional[int] = Field(..., description="The resource's id, or null if it was deleted.")
    name: str = Field(..., description="The resource's name, or empty if it was deleted.")
    record_locator: str = Field(..., description="The resource's record locator, the history's resource filter.")
    requests: int
    errors: int
    changes: int = Field(..., description="Its apply, delete, deploy and undeploy commands.")
    last_used_at: datetime = Field(..., description="When its last command was sent, in the range.")


class CliUsageQuery(UsageReportModel):
    """The report that a request asks for: its query string."""

    granularity: Granularity = "day"
    start: Optional[date] = Field(default=None, description="The range's first day. By default, from the granularity.")
    end: Optional[date] = Field(default=None, description="The range's last day. By default, today.")
    user: Optional[int] = Field(default=None, description="Only the commands of the user with this profile id.")
    api_key: Optional[str] = Field(default=None, description=API_KEY_DESCRIPTION)
    command: Optional[str] = Field(default=None, description="Only the commands of this name, e.g. apply.")
    thing: Optional[str] = Field(default=None, description="Only the commands about this kind, e.g. LLMClient.")


class CliUsageReport(UsageReportModel):
    """
    The cli's usage report: its totals, one row per period, oldest first, and its breakdowns.

    Every figure counts the journal's entries of the cli's commands, for as long as the journal keeps them, filtered
    by the query. The cli's ``prompt`` counts once, as ``Prompt`` ``prompt``; the LLMClient's own entry of it is
    in the LLMClient's reports. users, apiKeys, resources and failures list at most :data:`MAX_ROWS` rows, the most
    used first; accounts are a superuser's only.
    """

    granularity: Granularity
    start: date
    end: date
    user: Optional[int]
    api_key: Optional[str]
    command: Optional[str]
    thing: Optional[str]
    scope: UsageScope
    totals: CliUsageTotals
    periods: list[CliUsagePeriod]
    commands: list[CliUsageCommand]
    kinds: list[CliUsageKind]
    users: list[CliUsageUser]
    api_keys: list[CliUsageApiKey]
    accounts: list[CliUsageAccount]
    statuses: list[CliUsageStatus]
    failures: list[CliUsageFailure]
    resources: list[CliUsageResource]


class CliHistoryQuery(UsageReportModel):
    """The page of the cli's history that a request asks for: its query string."""

    before: Optional[str] = Field(
        default=None,
        description="The nextCursor of the previous page, for the commands before it. By default, the newest.",
    )
    limit: int = Field(default=HISTORY_PAGE_SIZE, ge=1, le=MAX_HISTORY_PAGE_SIZE)
    user: Optional[int] = Field(default=None, description="Only the commands of the user with this profile id.")
    api_key: Optional[str] = Field(default=None, description=API_KEY_DESCRIPTION)
    command: Optional[str] = Field(default=None, description="Only the commands of this name, e.g. apply.")
    thing: Optional[str] = Field(default=None, description="Only the commands about this kind, e.g. LLMClient.")
    resource: Optional[str] = Field(
        default=None, description="Only the commands that acted on the resource with this record locator."
    )
    errors_only: bool = Field(default=False, description="Only the commands that failed: a status of 400 or more.")
    changes_only: bool = Field(default=False, description="Only apply, delete, deploy and undeploy.")


class CliHistoryEntry(UsageReportModel):
    """One command: a journal entry."""

    id: str = Field(..., description="The key of the command's journal entry.")
    created_at: datetime = Field(..., description="When the command ended, in UTC.")
    user_profile_id: Optional[int] = Field(..., description="The sender's profile id, or null if anonymous.")
    username: str
    key_id: Optional[str] = Field(..., description="The API key's public identifier, or null for none.")
    key_name: str
    thing: str = Field(..., description="The kind of resource, e.g. LLMClient.")
    command: str = Field(..., description="The command, e.g. apply.")
    status: int = Field(..., description="The HTTP status of the response.")
    target_kind: str = Field(..., description="The kind of the resource that it acted on, e.g. llmclient, or empty.")
    target_name: str = Field(..., description="That resource's name, or empty, e.g. if it was deleted.")
    target_locator: str = Field(..., description="That resource's record locator, or empty.")
    message: Optional[str] = Field(..., description="The response's message, or its error, shortened; or null.")


class CliHistoryPage(UsageReportModel):
    """A page of the cli's history, newest first."""

    scope: UsageScope
    entries: list[CliHistoryEntry]
    next_cursor: Optional[str] = Field(..., description="The cursor of the next page, or null on the last page.")


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (CliUsageReport, CliHistoryPage)
"""The api's responses, whose schemas describe what the api sends.

Their dependencies are included with them.
"""

REQUEST_MODELS: tuple[type[BaseModel], ...] = (CliUsageQuery, CliHistoryQuery)
"""The api's requests."""


def contract_schema() -> SmarterDictType:
    """
    Return the contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model.

    The responses are described as the api sends them, and the requests as it accepts them, so a response's field that
    has a default is required, and a request's is not.

    :returns: The schema.
    """
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter cli usage api contract",
        description=(
            "The requests and responses of the usage reports of the Smarter cli's commands. Generated from "
            "smarter.apps.backoffice.api.web.cli.reports.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the contract's JSON Schema, as the text of ``cli-usage.schema.json``.

    :returns: The schema, as indented JSON with sorted keys and a final newline.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "HISTORY_PAGE_SIZE",
    "MAX_HISTORY_PAGE_SIZE",
    "MAX_ROWS",
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "CliCommandCount",
    "CliHistoryEntry",
    "CliHistoryPage",
    "CliHistoryQuery",
    "CliUsageAccount",
    "CliUsageApiKey",
    "CliUsageCommand",
    "CliUsageFailure",
    "CliUsageKind",
    "CliUsagePeriod",
    "CliUsageQuery",
    "CliUsageReport",
    "CliUsageResource",
    "CliUsageStatus",
    "CliUsageTotals",
    "CliUsageUser",
    "contract_schema",
    "contract_schema_json",
]
