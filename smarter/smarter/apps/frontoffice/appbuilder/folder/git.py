"""
The project page's Commit, Push and Pull commands, which run git in the user's connected folder.

Clicking a command counts as the user's approval, so the CLI does not request it again. A ``deny`` rule in the project's
permissions still takes precedence.
"""

import shlex
from dataclasses import dataclass
from typing import Literal

from django.utils.translation import gettext

from smarter.apps.frontoffice.appbuilder.assistant.folder import ConnectedFolder
from smarter.apps.frontoffice.appbuilder.signals import (
    app_git_failed,
    app_git_initiated,
    app_git_succeeded,
)

from .contract import OperationResult

GitCommand = Literal["commit", "push", "pull"]
"""The git commands that the page offers."""


@dataclass(frozen=True)
class GitOutcome:
    """The outcome of a git command."""

    succeeded: bool
    message: str = ""
    """The reason for a failure, translated for the user, or an empty string."""
    output: str = ""
    """The output of git."""


def commands_of(command: GitCommand, message: str) -> list[str]:
    """
    Return the command lines that implement one of the page's commands.

    :param command: The page's command.
    :param message: The commit message, which only ``commit`` uses.
    :returns: The command lines, in order of execution.
    """
    if command == "commit":
        # quote() escapes the message as a single shell argument, which prevents command injection.
        return ["git add --all", f"git commit --message {shlex.quote(message)}"]
    if command == "push":
        return ["git push --set-upstream origin HEAD"]
    return ["git pull --ff-only"]


def problem_of(folder: ConnectedFolder, command: GitCommand) -> str:
    """
    Check the preconditions of a command, based on the last reported state of the repository.

    :param folder: The user's folder.
    :param command: The page's command.
    :returns: A message for the user if the command cannot run, or an empty string.
    """
    git = folder.connection.git
    if command == "commit":
        if not git.changes:
            return gettext("Nothing changed since the last commit.")
        return ""
    if not git.remote:
        return gettext("This folder has no GitHub repository yet. Ask App Builder to help you make one.")
    if command == "push" and not git.has_commits:
        return gettext("Commit your changes first.")
    return ""


def refusal_of(result: OperationResult) -> str:
    """
    Return an error message if a command line did not succeed.

    :param result: The result that the CLI returned.
    :returns: A message for the user, or an empty string if the command line succeeded.
    """
    if result.status == "denied":
        return gettext("The rules on your computer don't allow this command.")
    if result.status == "timeout":
        return gettext("git took too long, and was stopped.")
    if result.status != "done":
        return gettext("Your computer couldn't run this command.")
    if result.exit_code != 0:
        return gettext("git reported a problem.")
    return ""


def run_commands(folder: ConnectedFolder, command: GitCommand, message: str) -> GitOutcome:
    """
    Run the command lines of one of the page's commands, stopping at the first failure.

    :param folder: The user's folder.
    :param command: The page's command.
    :param message: The commit message.
    :returns: The outcome.
    """
    problem = problem_of(folder, command)
    if problem:
        return GitOutcome(succeeded=False, message=problem)
    outputs = []
    for line in commands_of(command, message):
        result = folder.command(line, is_approved=True)
        outputs.append(result.output or result.message)
        refusal = refusal_of(result)
        if refusal:
            return GitOutcome(succeeded=False, message=refusal, output="\n".join(outputs).strip())
    return GitOutcome(succeeded=True, output="\n".join(outputs).strip())


def run_git(folder: ConnectedFolder, command: GitCommand, message: str) -> GitOutcome:
    """
    Run one of the page's commands, and send signals when it starts and when it succeeds or fails.

    :param folder: The user's folder.
    :param command: The page's command.
    :param message: The commit message.
    :returns: The outcome.
    """
    app_git_initiated.send(sender=run_git, project_id=folder.project_id, command=command)
    outcome = run_commands(folder, command, message)
    signal = app_git_succeeded if outcome.succeeded else app_git_failed
    signal.send(sender=run_git, project_id=folder.project_id, command=command)
    return outcome


__all__ = ["GitCommand", "GitOutcome", "run_git"]
