"""
The contract between the platform and ``smarter app connect``: the JSON that they exchange, as Pydantic models.

The cli sends every request, over HTTPS, and answers what it is asked. :data:`CONTRACT_VERSION` rises when a cli that
doesn't know of a change would do the wrong thing, and the platform then tells an older cli to update.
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
"""The version of this contract, which the cli names when it connects."""

MAXIMUM_FOLDER_FILES = 2_000
"""The most files of a folder that App Builder keeps a copy of."""

MAXIMUM_SENT_FILES = 50
"""The most files whose text the cli sends in one request."""

MAXIMUM_OUTPUT_LENGTH = 30_000
"""The most characters of a command's output that the cli sends."""

MAXIMUM_COMMAND_LENGTH = 4_000
"""The most characters of a command."""

ID_PATTERN = r"^[0-9a-f]{32}$"
"""The form of the ids of folders, connections and operations: a UUID, as 32 hexadecimal characters."""

DIGEST_PATTERN = r"^[0-9a-f]{64}$|^$"
"""The form of a file's digest: a SHA-256, as 64 hexadecimal characters, or empty for no file."""

OperationKind = Literal["read", "write", "delete", "bash"]
"""What the cli is asked to do."""

OperationStatus = Literal["done", "ask", "denied", "refused", "changed", "failed", "timeout"]
"""
What became of an operation.

- ``done``: it ran. A command that ran may still have failed: see its exit code.
- ``ask``: the permissions on the person's computer say to ask them first, and the platform didn't say that they agreed.
- ``denied``: the permissions deny it.
- ``refused``: the cli never does this, whatever the permissions say, e.g. write outside of the folder.
- ``changed``: the file isn't as App Builder last read it, so it was left alone. ``content`` is what it holds now.
- ``failed``: the computer couldn't do it.
- ``timeout``: the command ran for too long, and was stopped.
"""


class GitChange(AppBuilderModel):
    """A file that differs from the last commit."""

    path: str = Field(..., max_length=1_000)
    code: str = Field(..., max_length=2, description="git's own two letters for it, e.g. M, A, D or ??.")


class GitState(AppBuilderModel):
    """The folder's git repository."""

    branch: str = Field(default="", max_length=255)
    remote: str = Field(
        default="", max_length=1_000, description="The url of its remote, without credentials, or empty if it has none."
    )
    ahead: int = Field(default=0, ge=0, description="How many commits aren't pushed.")
    behind: int = Field(default=0, ge=0, description="How many commits of the remote's aren't pulled.")
    has_commits: bool = False
    changes: list[GitChange] = Field(default_factory=list, max_length=MAXIMUM_FOLDER_FILES)


class FolderRequest(AppBuilderModel):
    """What every request of the cli names."""

    project_id: str = Field(..., max_length=100, description="The project's hashed id, as its page's url has it.")


class ConnectRequest(FolderRequest):
    """Connect a folder to a project."""

    contract_version: int = Field(..., ge=1, description="The version of the contract that the cli knows.")
    client_version: str = Field(..., max_length=50, description="The cli's own version.")
    folder_id: str = Field(
        ..., pattern=ID_PATTERN, description="A random id, which the cli made for the folder and keeps in it."
    )
    folder_name: str = Field(..., min_length=1, max_length=MAXIMUM_FOLDER_NAME_LENGTH, description="Its own name only.")
    computer: str = Field(default="", max_length=100, description="The computer's name.")


class ConnectResponse(AppBuilderModel):
    """The folder is connected, in place of any other that the project had."""

    connection_id: str
    project_name: str
    files: int = Field(..., description="How many files the project has.")
    is_new_folder: bool = Field(
        ..., description="Whether the project was last connected to another folder, or to none."
    )


class ConnectedRequest(FolderRequest):
    """What every request of a connected cli names."""

    connection_id: str = Field(..., pattern=ID_PATTERN)


class FolderFile(AppBuilderModel):
    """A file, with its text."""

    path: str = Field(..., min_length=1, max_length=MAXIMUM_PATH_LENGTH)
    content: str = Field(..., max_length=MAXIMUM_FILE_LENGTH)


class SyncRequest(ConnectedRequest):
    """What the folder has now."""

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
    """A file to write in the folder."""

    expected_digest: str = Field(..., description="Write it only if the file has this digest, or is missing if empty.")


class FileToDelete(AppBuilderModel):
    """A file to delete from the folder."""

    path: str
    expected_digest: str = Field(..., description="Delete it only if the file has this digest.")


class SyncResponse(AppBuilderModel):
    """What to change in the folder, and what to send."""

    write: list[FileToWrite]
    delete: list[FileToDelete]
    send: list[str] = Field(..., description="The paths of the files whose text the next request sends.")
    conflicts: list[str] = Field(
        ..., description="The paths of the files that changed on both sides, which App Builder asks the person about."
    )


class Operation(AppBuilderModel):
    """What the cli is asked to do in the folder."""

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
    """What to do next, or nothing: the cli then asks again."""

    operation: Optional[Operation]


class OperationResult(AppBuilderModel):
    """What became of an operation."""

    status: OperationStatus
    message: str = Field(default="", max_length=2_000, description="Why, for every status but done.")
    content: Optional[str] = Field(default=None, max_length=MAXIMUM_FILE_LENGTH, description="The file's text.")
    exit_code: Optional[int] = Field(default=None, description="The command's.")
    output: str = Field(default="", max_length=MAXIMUM_OUTPUT_LENGTH, description="What the command printed.")


class ResultRequest(ConnectedRequest):
    """The answer to an operation."""

    operation_id: str = Field(..., pattern=ID_PATTERN)
    result: OperationResult


class FolderAccepted(AppBuilderModel):
    """The answer to a request that has nothing to return."""

    accepted: Literal[True] = True


class FolderError(AppBuilderModel):
    """The answer to a request that failed."""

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
"""The models whose JSON the cli and the platform exchange."""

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
