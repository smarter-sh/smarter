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
    """
    A file in the connected folder that differs from the last commit.

    The CLI reads the changes from ``git status``, and sends them in the ``git`` field of each ``SyncRequest``. The web
    console lists them beside its Commit button. ``path`` is the file's path in the folder. ``code`` is git's own status
    for the file, such as ``M`` for a modified file or ``??`` for one that git doesn't track.
    """

    path: str = Field(..., max_length=1_000)
    code: str = Field(..., max_length=2, description="git's own two letters for it, e.g. M, A, D or ??.")


class GitState(AppBuilderModel):
    """
    The state of the git repository in the connected folder, as the CLI last reported it.

    The CLI sends a ``GitState`` with each ``SyncRequest``. The platform cannot access the repository itself, so it
    relies on the last report to tell the user and App Builder what is left to commit, push or pull. Every field has a
    default, which stands for a folder without a repository.

    **Fields**

    - ``branch``: the current branch, or empty.
    - ``remote``: the URL of the remote repository. The CLI removes any credentials from it. It is empty if there is no
      remote.
    - ``ahead`` and ``behind``: the number of commits that are not pushed, and not pulled.
    - ``has_commits``: whether the repository has any commits.
    - ``changes``: the files that differ from the last commit.
    """

    branch: str = Field(default="", max_length=255)
    remote: str = Field(
        default="", max_length=1_000, description="The url of its remote, without credentials, or empty if it has none."
    )
    ahead: int = Field(default=0, ge=0, description="How many commits aren't pushed.")
    behind: int = Field(default=0, ge=0, description="How many commits of the remote's aren't pulled.")
    has_commits: bool = False
    changes: list[GitChange] = Field(default_factory=list, max_length=MAXIMUM_FOLDER_FILES)


class FolderRequest(AppBuilderModel):
    """
    The base of every request from the CLI, which identifies the project that the request is about.

    ``project_id`` is the hashed id, which the user copies as part of the ``smarter app connect`` command from the
    project's page. The platform authenticates the request with the user's API key, and answers with the code
    ``not_found`` if that user has no such project.
    """

    project_id: str = Field(..., max_length=100, description="The project's hashed id, as its page's url has it.")


class ConnectRequest(FolderRequest):
    """
    The first request of ``smarter app connect``, which connects a folder to a project.

    The platform answers with a ``ConnectResponse``. If the project is already connected to a folder, this one takes its
    place, and the next request from the other folder is rejected with the code ``replaced``.

    **Fields**

    - ``contract_version``: the version of this contract that the CLI implements. If the platform's version differs, the
      request is rejected with the code ``update_cli``.
    - ``client_version``: the release of the CLI, for information only.
    - ``folder_id``: a random id that the CLI creates once and stores in the folder. It lets the platform recognize a
      folder that was connected before, even if the user has renamed it.
    - ``folder_name``: the folder's own name, without the path that leads to it.
    - ``computer``: the name of the computer, which the web console displays.
    """

    contract_version: int = Field(..., ge=1, description="The version of the contract that the cli knows.")
    client_version: str = Field(..., max_length=50, description="The cli's own version.")
    folder_id: str = Field(
        ..., pattern=ID_PATTERN, description="A random id, which the cli made for the folder and keeps in it."
    )
    folder_name: str = Field(..., min_length=1, max_length=MAXIMUM_FOLDER_NAME_LENGTH, description="Its own name only.")
    computer: str = Field(default="", max_length=100, description="The computer's name.")


class ConnectResponse(AppBuilderModel):
    """
    Confirmation that the folder is connected, with the id that every later request must contain.

    **Fields**

    - ``connection_id``: identifies this connection. It changes each time a folder is connected, so that the platform
      can reject the requests of a connection that was replaced.
    - ``project_name``: the app's name, which the CLI can show to the user.
    - ``files``: the number of files in the project, which the first synchronization compares with the folder.
    - ``is_new_folder``: true if this folder is not the one that was connected last. The platform then treats a file
      that is missing in the folder as one to write there, not as one that the user deleted.
    """

    connection_id: str
    project_name: str
    files: int = Field(..., description="How many files the project has.")
    is_new_folder: bool = Field(
        ..., description="Whether the project was last connected to another folder, or to none."
    )


class ConnectedRequest(FolderRequest):
    """
    A request from a CLI that is connected, which identifies the connection as well as the project.

    The CLI sends it as it is to ask for the next operation, and to disconnect. ``SyncRequest`` and ``ResultRequest``
    add their own fields.

    ``connection_id`` comes from the ``ConnectResponse``. A connection expires if the CLI sends no request for 75
    seconds. The platform then rejects the request with the code ``expired``, and with ``replaced`` if another folder
    was connected in the meantime.
    """

    connection_id: str = Field(..., pattern=ID_PATTERN)


class FolderFile(AppBuilderModel):
    """
    A file's path and its whole text, as the CLI and the platform send files to each other.

    In a ``SyncRequest``, a ``FolderFile`` is a file whose text the platform asked for. ``FileToWrite`` extends it for
    the other direction. ``path`` is relative to the folder and uses forward slashes. ``content`` is text: a file that
    is too long, or that isn't text, is not synchronized.
    """

    path: str = Field(..., min_length=1, max_length=MAXIMUM_PATH_LENGTH)
    content: str = Field(..., max_length=MAXIMUM_FILE_LENGTH)


class SyncRequest(ConnectedRequest):
    """
    A report of what is in the folder, with which the CLI and the platform find out what has changed.

    The CLI sends a ``SyncRequest`` when something in the folder changes, and otherwise about every 20 seconds. It
    contains the digest of each file rather than the text, so most reports are small. The platform compares the digests
    with the project, and answers with a ``SyncResponse``, which may ask for the text of some files. The CLI sends those
    in ``contents`` of its next ``SyncRequest``.

    **Fields**

    - ``files``: the SHA-256 digest of each file, by its path. A file that the project has and that is missing here
      counts as deleted by the user.
    - ``skipped``: the files that neither side may change, so that the platform doesn't mistake them for deleted ones.
    - ``contents``: the texts that the previous response asked for. The platform ignores a text that no longer matches
      its digest in ``files``.
    - ``rules``: the permission rules on the user's computer, from which the platform determines whether App Builder
      must ask the user before it runs a command.
    - ``git``: the state of the folder's git repository.
    """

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
    """
    A file that the CLI must create or replace in the folder, because the project has a newer version.

    The user may change the file while the response is on its way. The CLI therefore writes ``content`` only if the file
    in the folder still has the digest in ``expected_digest``. If ``expected_digest`` is empty, the file must not exist
    yet. Otherwise, the CLI leaves the file alone, and the next ``SyncRequest`` reports the user's change.
    """

    expected_digest: str = Field(..., description="Write it only if the file has this digest, or is missing if empty.")


class FileToDelete(AppBuilderModel):
    """
    A file that the CLI must delete from the folder, because it was deleted from the project.

    The CLI deletes the file at ``path`` only if it still has the digest in ``expected_digest``, so that a change that
    the user makes in the meantime isn't lost.
    """

    path: str
    expected_digest: str = Field(..., description="Delete it only if the file has this digest.")


class SyncResponse(AppBuilderModel):
    """
    What the CLI must do so that the folder and the project have the same files.

    All of the lists are empty if the two are already identical, as they usually are.

    **Fields**

    - ``write`` and ``delete``: the files that changed in the project, which the CLI writes to the folder or deletes
      from it.
    - ``send``: the paths of files that changed in the folder. The CLI sends their texts in the ``contents`` of its next
      ``SyncRequest``.
    - ``conflicts``: the paths of files that changed on both sides. The CLI must leave these alone. App Builder asks the
      user which version to keep, and resolves the conflict with an ``Operation``.
    """

    write: list[FileToWrite]
    delete: list[FileToDelete]
    send: list[str] = Field(..., description="The paths of the files whose text the next request sends.")
    conflicts: list[str] = Field(
        ..., description="The paths of the files that changed on both sides, which App Builder asks the person about."
    )


class Operation(AppBuilderModel):
    """
    Something that App Builder needs done in the folder: read, write or delete a file, or run a command.

    The platform cannot reach the user's computer, so the CLI receives the ``Operation`` in a ``NextResponse``, performs
    it, and sends the outcome in a ``ResultRequest``. The CLI evaluates the permission rules on the user's computer
    before it does anything, and its decision is final.

    **Fields**

    - ``id``: identifies the operation, and is the ``operation_id`` of the result.
    - ``kind``: ``read``, ``write``, ``delete`` or ``bash``. It determines which other fields apply: ``path`` for the
      first three, ``content`` for ``write``, and ``command`` for ``bash``.
    - ``expected_digest``: protects the user's changes to a file. If the file in the folder has another digest, the CLI
      changes nothing, and the status of the result is ``changed``. An empty string means that the file must not exist,
      and null that the CLI doesn't check.
    - ``is_approved``: whether the user has already approved the operation. If the rules require approval and it is
      false, the status of the result is ``ask``.
    - ``is_always``: whether the user approved it for good. The CLI then adds a rule that allows exactly this command.
    - ``timeout_seconds``: how long a command may run before the CLI stops it.
    """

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
    """
    The next operation for the CLI to perform, or null if App Builder needs nothing at the moment.

    The CLI asks for the next operation with a ``ConnectedRequest``. The platform delays its answer until there is an
    operation, for up to 24 seconds. If ``operation`` is null, the CLI sends the request again at once, which also keeps
    the connection from expiring.
    """

    operation: Optional[Operation]


class OperationResult(AppBuilderModel):
    """
    The outcome of an operation that the CLI performed, or refused to perform.

    App Builder's LLM reads the result, and decides what to do next.

    **Fields**

    - ``status``: ``done`` if the operation was performed. ``ask`` or ``denied`` if the permission rules prevented it,
      ``refused`` if the CLI never performs such an operation, ``changed`` if the file is not as App Builder last read
      it, ``timeout`` if the command took too long, and ``failed`` for any other error.
    - ``message``: the reason, for every status except ``done``.
    - ``content``: the file's text, for ``read``, or the file's current text if the status is ``changed``.
    - ``exit_code`` and ``output``: the command's exit code, and what it printed. A command that ran and failed has the
      status ``done`` and an exit code other than 0.
    """

    status: OperationStatus
    message: str = Field(default="", max_length=2_000, description="Why, for every status but done.")
    content: Optional[str] = Field(default=None, max_length=MAXIMUM_FILE_LENGTH, description="The file's text.")
    exit_code: Optional[int] = Field(default=None, description="The command's.")
    output: str = Field(default="", max_length=MAXIMUM_OUTPUT_LENGTH, description="What the command printed.")


class ResultRequest(ConnectedRequest):
    """
    The request with which the CLI returns the result of an operation.

    ``operation_id`` is the ``id`` of the ``Operation``, by which the platform finds the App Builder tool that waits for
    the ``result``. The CLI should send it as soon as the operation has ended, because App Builder stops waiting a few
    seconds after the operation's own time limit. The platform answers with a ``FolderAccepted``.
    """

    operation_id: str = Field(..., pattern=ID_PATTERN)
    result: OperationResult


class FolderAccepted(AppBuilderModel):
    """
    Confirmation that the platform has processed a request for which it has nothing to return.

    It is the answer to a ``ResultRequest``, and to the request that disconnects the folder. ``accepted`` is always
    true: a request that is rejected gets a ``FolderError`` instead.
    """

    accepted: Literal[True] = True


class FolderError(AppBuilderModel):
    """
    The answer to a request that the platform rejected, with a reason for the user and a code for the CLI.

    ``error`` is a sentence that the CLI can show to the user. ``code`` tells the CLI what to do, and the HTTP status
    depends on it:

    - ``invalid`` (400): the request doesn't conform to this contract. ``error`` names the fields, and not their values.
    - ``not_found`` (404): the user has no such project. The answer is the same if the project belongs to somebody else.
    - ``expired`` (409): the CLI sent no request for too long. It can connect the folder again.
    - ``replaced`` (409): another folder was connected to the project, so this one must stop.
    - ``update_cli`` (426): the CLI implements another version of this contract than the platform. The user must update
      it.
    """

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
