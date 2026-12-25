"""
The page's Commit, Push and Pull commands, which run git in the person's connected folder.

The person's click is their agreement, so the cli isn't told to ask them again. A rule that denies the command still does.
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
"""What the person may ask for."""


@dataclass(frozen=True)
class GitOutcome:
    """What became of a command."""

    succeeded: bool
    message: str = ""
    """Why it didn't, in the person's language, or empty."""
    output: str = ""
    """What git printed."""


def commands_of(command: GitCommand, message: str) -> list[str]:
    """
    Return the command lines of one of the page's commands.

    :param command: The page's command.
    :param message: The commit's message.
    :returns: The command lines, in order.
    """
    if command == "commit":
        # quote() makes the message one word of the shell's, whatever it holds.
        return ["git add --all", f"git commit --message {shlex.quote(message)}"]
    if command == "push":
        return ["git push --set-upstream origin HEAD"]
    return ["git pull --ff-only"]


def problem_of(folder: ConnectedFolder, command: GitCommand) -> str:
    """
    Return why a command can't run now.

    :param folder: The person's folder.
    :param command: The command.
    :returns: What the person is told, or empty.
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
    Return why a command line didn't succeed.

    :param result: What the cli said.
    :returns: What the person is told, or empty if it succeeded.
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
    Run the command lines of one of the page's commands, up to the first that fails.

    :param folder: The person's folder.
    :param command: The command.
    :param message: The commit's message.
    :returns: What became of it.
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
    Run one of the page's commands, and announce how it goes.

    :param folder: The person's folder.
    :param command: The command.
    :param message: The commit's message.
    :returns: What became of it.
    """
    app_git_initiated.send(sender=run_git, project_id=folder.project_id, command=command)
    outcome = run_commands(folder, command, message)
    signal = app_git_succeeded if outcome.succeeded else app_git_failed
    signal.send(sender=run_git, project_id=folder.project_id, command=command)
    return outcome


__all__ = ["GitCommand", "GitOutcome", "run_git"]
