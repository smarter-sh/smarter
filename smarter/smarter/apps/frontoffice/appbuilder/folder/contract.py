"""
The contract with the Smarter CLI: the JSON messages that synchronize a folder with a project.

``smarter app connect`` runs on the user's computer, and its release may be older or newer than the platform's.
``contract.py`` defines each message between the two as a Pydantic model, so that both sides agree on every field.

**How it works**

The CLI sends every request, over HTTPS, and the platform answers each one:

- :class:`ConnectRequest` connects the folder. :class:`ConnectResponse` contains the ``connection_id``, which every
  later request includes.
- :class:`SyncRequest` reports the files in the folder. :class:`SyncResponse` lists the files that the CLI must write,
  delete and send.
- :class:`ConnectedRequest` requests the next operation. :class:`NextResponse` contains an :class:`Operation`, such as a
  command to run.
- :class:`ResultRequest` submits an :class:`OperationResult`. :class:`FolderAccepted` acknowledges it.

If the platform rejects a request, it answers with a :class:`FolderError`, whose ``code`` identifies the reason.

**Changing the contract**

Increment :data:`CONTRACT_VERSION` for any change that a CLI unaware of the change would handle incorrectly. The
platform rejects a CLI whose contract version differs from its own, and instructs the user to update the CLI.

The models are part of the platform's OpenAPI document. Pydantic adds the docstring of each model to the document, so
write it for the developers of API clients, and run ``make api-contract`` after a change.
"""

from typing import Literal, Optional

from pydantic import Field

from smarter.apps.frontoffice.appbuilder.assistant.permissions import PermissionRules
from smarter.apps.frontoffice.appbuilder.const import MAXIMUM_FILE_LENGTH
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.models.app_file import MAXIMUM_PATH_LENGTH
from smarter.apps.frontoffice.appbuilder.models.app_project import (
    MAXIMUM_FOLDER_NAME_LENGTH,
)

CONTRACT_VERSION = 1
"""The version of this contract, which the CLI specifies when it connects."""

MAXIMUM_FOLDER_FILES = 2_000
"""The maximum number of files in a folder that App Builder synchronizes."""

MAXIMUM_SENT_FILES = 50
"""The maximum number of files whose content the CLI may send in a single request."""

MAXIMUM_OUTPUT_LENGTH = 30_000
"""The maximum length, in characters, of the command output that the CLI sends."""

MAXIMUM_COMMAND_LENGTH = 4_000
"""The maximum length of a command, in characters."""

ID_PATTERN = r"^[0-9a-f]{32}$"
"""The format of folder, connection and operation ids: a UUID, as 32 hexadecimal characters."""

DIGEST_PATTERN = r"^[0-9a-f]{64}$|^$"
"""The format of a file digest: a SHA-256 hash, as 64 hexadecimal characters, or an empty string if there is no file."""

OperationKind = Literal["read", "write", "delete", "bash"]
"""The operations that the CLI can perform."""

OperationStatus = Literal["done", "ask", "denied", "refused", "changed", "failed", "timeout"]
"""The outcome of an operation.

- ``done``: the operation was performed. A command may nevertheless have failed: check its exit code.
- ``ask``: the permission rules on the user's computer require approval, and the platform did not indicate that the user
  had given it.
- ``denied``: a permission rule denies the operation.
- ``refused``: the CLI never performs this operation, regardless of the permission rules, e.g. writing outside of the
  folder.
- ``changed``: the file has changed since App Builder last read it, so it was not modified. ``content`` is its current
  text.
- ``failed``: an error occurred on the user's computer.
- ``timeout``: the command exceeded its time limit and was terminated.
"""


class GitChange(AppBuilderModel):
    """A file that differs from the last commit."""

    path: str = Field(..., max_length=1_000)
    code: str = Field(..., max_length=2, description="git's own two letters for it, e.g. M, A, D or ??.")


class GitState(AppBuilderModel):
    """The state of the folder's git repository."""

    branch: str = Field(default="", max_length=255)
    remote: str = Field(
        default="", max_length=1_000, description="The url of its remote, without credentials, or empty if it has none."
    )
    ahead: int = Field(default=0, ge=0, description="How many commits aren't pushed.")
    behind: int = Field(default=0, ge=0, description="How many commits of the remote's aren't pulled.")
    has_commits: bool = False
    changes: list[GitChange] = Field(default_factory=list, max_length=MAXIMUM_FOLDER_FILES)


class FolderRequest(AppBuilderModel):
    """Base class of the CLI's requests, all of which identify a project."""

    project_id: str = Field(..., max_length=100, description="The project's hashed id, as its page's url has it.")


class ConnectRequest(FolderRequest):
    """A request to connect a folder to a project."""

    contract_version: int = Field(..., ge=1, description="The version of the contract that the cli knows.")
    client_version: str = Field(..., max_length=50, description="The cli's own version.")
    folder_id: str = Field(
        ..., pattern=ID_PATTERN, description="A random id, which the cli made for the folder and keeps in it."
    )
    folder_name: str = Field(..., min_length=1, max_length=MAXIMUM_FOLDER_NAME_LENGTH, description="Its own name only.")
    computer: str = Field(default="", max_length=100, description="The computer's name.")


class ConnectResponse(AppBuilderModel):
    """Confirmation that the folder is connected, replacing any previous connection of the project."""

    connection_id: str
    project_name: str
    files: int = Field(..., description="How many files the project has.")
    is_new_folder: bool = Field(
        ..., description="Whether the project was last connected to another folder, or to none."
    )


class ConnectedRequest(FolderRequest):
    """Base class of the requests of a connected CLI, which also identify the connection."""

    connection_id: str = Field(..., pattern=ID_PATTERN)


class FolderFile(AppBuilderModel):
    """A file and its text."""

    path: str = Field(..., min_length=1, max_length=MAXIMUM_PATH_LENGTH)
    content: str = Field(..., max_length=MAXIMUM_FILE_LENGTH)


class SyncRequest(ConnectedRequest):
    """The current state of the folder."""

    files: dict[str, str] = Field(
        ...,
        max_length=MAXIMUM_FOLDER_FILES,
        description="The digest of each file that git doesn't ignore, by its path, with the permissions' own.",
    )
    skipped: list[str] = Field(
        default_factory=list,
        max_length=10 * MAXIMUM_FOLDER_FILES,
        description="The paths of the files that are left alone on both sides: too long, not text, denied by the rules on "
        "this computer, or impossible to write there.",
    )
    contents: list[FolderFile] = Field(
        default_factory=list, max_length=MAXIMUM_SENT_FILES, description="The files that the last answer asked for."
    )
    rules: PermissionRules = Field(
        default_factory=PermissionRules, description="The permissions on this computer, which only the cli enforces."
    )
    git: GitState = Field(default_factory=GitState)


class FileToWrite(FolderFile):
    """A file that the CLI must write to the folder."""

    expected_digest: str = Field(..., description="Write it only if the file has this digest, or is missing if empty.")


class FileToDelete(AppBuilderModel):
    """A file that the CLI must delete from the folder."""

    path: str
    expected_digest: str = Field(..., description="Delete it only if the file has this digest.")


class SyncResponse(AppBuilderModel):
    """The changes that the CLI must make to the folder, and the files that it must send."""

    write: list[FileToWrite]
    delete: list[FileToDelete]
    send: list[str] = Field(..., description="The paths of the files whose text the next request sends.")
    conflicts: list[str] = Field(
        ..., description="The paths of the files that changed on both sides, which App Builder asks the person about."
    )


class Operation(AppBuilderModel):
    """An operation for the CLI to perform in the folder."""

    id: str
    kind: OperationKind
    path: str = Field(default="", description="The file's path in the folder, for read, write and delete.")
    content: str = Field(default="", description="The file's new text, for write.")
    expected_digest: Optional[str] = Field(
        default=None,
        description="The digest that the file must have, or empty if there must be no file. Null checks nothing.",
    )
    command: str = Field(default="", description="The command, for bash. It runs in the folder.")
    is_approved: bool = Field(default=False, description="Whether the person agreed to it, in the chat or the page.")
    is_always: bool = Field(
        default=False, description="Whether they agreed to it for good, which adds a rule for exactly this command."
    )
    timeout_seconds: int = Field(default=30, ge=1, le=600)


class NextResponse(AppBuilderModel):
    """The next operation, or null if there is none yet, in which case the CLI polls again."""

    operation: Optional[Operation]


class OperationResult(AppBuilderModel):
    """The outcome of an operation."""

    status: OperationStatus
    message: str = Field(default="", max_length=2_000, description="Why, for every status but done.")
    content: Optional[str] = Field(default=None, max_length=MAXIMUM_FILE_LENGTH, description="The file's text.")
    exit_code: Optional[int] = Field(default=None, description="The command's.")
    output: str = Field(default="", max_length=MAXIMUM_OUTPUT_LENGTH, description="What the command printed.")


class ResultRequest(ConnectedRequest):
    """A request that submits the result of an operation."""

    operation_id: str = Field(..., pattern=ID_PATTERN)
    result: OperationResult


class FolderAccepted(AppBuilderModel):
    """An acknowledgement of a request that returns no data."""

    accepted: Literal[True] = True


class FolderError(AppBuilderModel):
    """The response to a request that was rejected."""

    error: str
    code: Literal["invalid", "not_found", "expired", "replaced", "update_cli"] = Field(
        ...,
        description="invalid: the request is wrong. not_found: the person has no such project. expired: this "
        "folder was gone for too long: connect it again. replaced: another folder was connected since. update_cli: the cli is too old.",
    )


FOLDER_MODELS: tuple[type[AppBuilderModel], ...] = (
    ConnectRequest,
    ConnectResponse,
    ConnectedRequest,
    SyncRequest,
    SyncResponse,
    NextResponse,
    ResultRequest,
    FolderAccepted,
    FolderError,
)
"""The models of the messages that the CLI and the platform exchange."""

__all__ = [
    "CONTRACT_VERSION",
    "DIGEST_PATTERN",
    "FOLDER_MODELS",
    "MAXIMUM_COMMAND_LENGTH",
    "MAXIMUM_OUTPUT_LENGTH",
    "MAXIMUM_SENT_FILES",
    "ConnectRequest",
    "ConnectResponse",
    "ConnectedRequest",
    "FileToDelete",
    "FileToWrite",
    "FolderAccepted",
    "FolderError",
    "FolderFile",
    "GitChange",
    "GitState",
    "NextResponse",
    "Operation",
    "OperationKind",
    "OperationResult",
    "OperationStatus",
    "ResultRequest",
    "SyncRequest",
    "SyncResponse",
]
