"""
The connected folder: how App Builder works with files on the user's own computer.

Smarter saves an app's files in its database, and the user can design and apply the entire app in the web console. A user who wants the
app's files on their own computer, for example in a git repository, connects a folder to the project: the user installs the Smarter
CLI, and runs ``smarter app connect`` in the folder. While ``smarter app connect`` runs, Smarter keeps the folder and the database
synchronized, and App Builder writes each file to the folder first.

**How it works**

The Smarter CLI does the work on the user's computer, on App Builder's behalf. App Builder asks the CLI for one of four operations:

- :meth:`ConnectedFolder.read` reads a file.
- :meth:`ConnectedFolder.write` writes a file.
- :meth:`ConnectedFolder.delete` deletes a file.
- :meth:`ConnectedFolder.command` runs a command, such as ``git status``.

Each method sends an :class:`~smarter.apps.frontoffice.appbuilder.folder.contract.Operation` to the CLI, with
:func:`~smarter.apps.frontoffice.appbuilder.folder.channel.run_operation`, and waits for the CLI to return the result. The CLI checks
each operation against the permission rules in the folder, and makes the final decision on whether to carry out the operation.

**How Smarter protects the user's edits**

The user and App Builder can edit the same file at the same time. When App Builder writes a file, App Builder also sends the CLI a
digest of the text that App Builder last read. The CLI writes the file only if the file in the folder still matches the digest. For
example:

1. App Builder reads the manifest of the clinic's LLMClient.
2. The user changes the LLMClient's greeting in a text editor, and saves the manifest.
3. App Builder tries to write its own change to the manifest.
4. The CLI detects the user's change, and returns the user's version of the manifest to App Builder.
5. App Builder makes its change to the user's version, and writes the manifest again.

A file can also change in both the folder and the database while the folder is disconnected. Smarter then keeps both versions, and
:meth:`ConnectedFolder.instructions` tells the LLM to ask the user which version to keep.
"""

from typing import Optional

from smarter.apps.frontoffice.appbuilder.folder.channel import (
    FolderConnection,
    FolderNotConnectedError,
    connection_of,
    new_id,
    run_operation,
)
from smarter.apps.frontoffice.appbuilder.folder.commands import decide_command
from smarter.apps.frontoffice.appbuilder.folder.contract import (
    Operation,
    OperationResult,
)
from smarter.apps.frontoffice.appbuilder.folder.sync import NO_FILE
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.apps.frontoffice.appbuilder.signals import (
    app_folder_operation_failed,
    app_folder_operation_initiated,
    app_folder_operation_succeeded,
)

from .permissions import Decision

COMMAND_SECONDS = 120
"""The timeout, in seconds, of a command."""

FILE_SECONDS = 30
"""The timeout, in seconds, of an operation that reads, writes or deletes a file."""

NOT_CONNECTED = "The person's folder is no longer connected. Ask them whether smarter app connect still runs."
"""The error message that the LLM receives when the CLI disconnects during a prompt."""


class ConnectedFolder:
    """
    The folder on the user's computer that the user connected to a project.

    :meth:`of_project` returns the project's :class:`ConnectedFolder`, or None if the user has no folder connected. If the CLI
    disconnects during an operation, the operation returns the status ``failed``, with a message that tells the LLM to ask the user
    whether ``smarter app connect`` is still running.

    :param project_id: The project's id.
    :param connection: The folder's state, as most recently reported by the CLI.
    """

    def __init__(self, project_id: int, connection: FolderConnection):
        self.project_id = project_id
        self.connection = connection

    @classmethod
    def of_project(cls, project_id: int) -> Optional["ConnectedFolder"]:
        """
        Return the folder that is connected to a project.

        :param project_id: The project's id.
        :returns: The folder, or None if no folder is connected or its initial synchronization has not completed.
        """
        connection = connection_of(project_id)
        if connection is None or not connection.is_synced:
            return None
        return cls(project_id, connection)

    def run(self, operation: Operation) -> OperationResult:
        """
        Run an operation in the folder, and wait for its outcome.

        Signals are sent when the operation starts, and when it succeeds or fails.

        :param operation: The operation.
        :returns: The outcome. Its status is ``failed`` if the folder is no longer connected.
        """
        event = {"project_id": self.project_id, "operation_id": operation.id, "kind": operation.kind}
        app_folder_operation_initiated.send(sender=self.__class__, **event)
        try:
            result = run_operation(self.project_id, operation)
        except FolderNotConnectedError:
            result = OperationResult(status="failed", message=NOT_CONNECTED)
        # only commands have an exit code. A command that ran but returned a nonzero exit code counts as failed.
        if result.status == "done" and not result.exit_code:
            app_folder_operation_succeeded.send(sender=self.__class__, **event)
        else:
            app_folder_operation_failed.send(sender=self.__class__, status=result.status, **event)
        return result

    def write(self, path: str, content: str, expected: Optional[str]) -> OperationResult:
        """
        Write a file.

        The operation is marked as approved, because the user's approval, if the permission rules require it, is
        obtained before the tool runs.

        :param path: The file's path.
        :param content: The new text.
        :param expected: The text that the file must currently have for the write to proceed, or None if it must not
            exist.
        :returns: The outcome of the operation.
        """
        expected_digest = NO_FILE if expected is None else content_digest(expected)
        operation = Operation(
            id=new_id(),
            kind="write",
            path=path,
            content=content,
            expected_digest=expected_digest,
            is_approved=True,
            timeout_seconds=FILE_SECONDS,
        )
        return self.run(operation)

    def delete(self, path: str, expected: str) -> OperationResult:
        """
        Delete a file.

        :param path: The file's path.
        :param expected: The text that the file must currently have for the deletion to proceed.
        :returns: The outcome of the operation.
        """
        operation = Operation(
            id=new_id(),
            kind="delete",
            path=path,
            expected_digest=content_digest(expected),
            is_approved=True,
            timeout_seconds=FILE_SECONDS,
        )
        return self.run(operation)

    def read(self, path: str) -> OperationResult:
        """
        Read a file.

        :param path: The file's path.
        :returns: The outcome of the operation, which includes the file's text.
        """
        return self.run(Operation(id=new_id(), kind="read", path=path, timeout_seconds=FILE_SECONDS))

    def decide(self, command: str) -> Decision:
        """
        Evaluate the user's permission rules for a command.

        The result determines whether to request the user's approval. It is not authoritative: the CLI evaluates the
        rules again, using the file on the user's computer.

        :param command: The command line.
        :returns: The decision.
        """
        return decide_command(self.connection.rules, command)

    def command(self, command: str, is_approved: bool, is_always: bool = False) -> OperationResult:
        """
        Run a command in the folder.

        :param command: The command line.
        :param is_approved: Whether the user approved the command.
        :param is_always: Whether the user approved the command permanently.
        :returns: The outcome of the operation.
        """
        operation = Operation(
            id=new_id(),
            kind="bash",
            command=command,
            is_approved=is_approved,
            is_always=is_always,
            timeout_seconds=COMMAND_SECONDS,
        )
        return self.run(operation)

    def instructions(self) -> str:
        """
        Describe the folder for the system prompt.

        :returns: The folder's name, the state of its git repository, and any files that have synchronization conflicts.
        """
        git = self.connection.git
        lines = [
            f"The person's folder {self.connection.folder_name} is connected. The files there are the app's files: what "
            "you write appears in it at once, and what the person changes there reaches you.",
            f"Git: branch {git.branch or '(none)'}, {len(git.changes)} files changed since the last commit, "
            f"{git.ahead} commits to push, {git.behind} to pull. "
            f"{'It has a remote repository.' if git.remote else 'It has no remote repository yet.'}",
        ]
        if not git.has_commits:
            lines.append("Nothing was committed yet.")
        if self.connection.conflicts:
            paths = ", ".join(self.connection.conflicts)
            lines.append(
                f"These files changed both here and in the folder, so neither was touched: {paths}. Read each one with "
                "your tool, which returns both versions, tell the person in plain words how they differ, ask which to "
                "keep, and then use your tool to keep it."
            )
        return "\n\n".join(lines)


NO_FOLDER = (
    "No folder is connected, and you don't need one to work. Your tools write the design, the manifests and the SQL "
    "scripts to the app on the platform, where the person sees them at once and can apply them. Never ask for a folder "
    "before you write. Only commands, commits and pushes need one. If the "
    "person wants its files on their computer or on GitHub, tell them to click Connect a folder, the blue button at the top of "
    "the page. It opens a guide of six steps for macOS and Windows, which starts with a terminal window and ends with "
    "smarter app connect. The guide has every command, so send them there rather than writing commands of your own.\n\n"
    "Most people have never used a terminal, so help them through it one step at a time: ask which step they are at, and "
    "what the window says. They are right to be careful with software that they are asked to install. If they ask, "
    "explain that the smarter command does for Smarter what the AWS CLI does for Amazon Web Services: it lets their own "
    "computer work with their account. It is open source. It calls this Smarter and no other address, over an encrypted "
    "connection that it opens itself, and it only works while its window is open. What they manage in the web console they can also manage "
    "with it, which is how power users work with Smarter. While a folder is connected, it reads, changes and sends the text files "
    "of the one folder that they choose, leaves out .env files and what git ignores, and runs a command there only if their rules "
    "allow it or they agree to it in this chat. A command that they agree to can do whatever they can do on their computer, "
    "and what you read goes to the AI service that answers them, so never call it free of risk. They don't have to "
    "install it to design and apply an app. They make the API key in step 4 of the guide: never ask for it, and if they paste "
    "it here, ask them to delete that key and to make a new one."
)
"""The instructions that the system prompt contains while no folder is connected."""

__all__ = ["COMMAND_SECONDS", "NOT_CONNECTED", "NO_FOLDER", "ConnectedFolder"]
