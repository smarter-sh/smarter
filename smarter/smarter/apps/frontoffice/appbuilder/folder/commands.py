"""
What a project's permissions say of a command.

The cli decides, from the file on the person's computer. The platform reads its copy of the rules the same way, only to
know when to ask the person in the chat before it sends a command. ``data/command-permissions.json`` lists commands with
the decision for each, and both sides' tests read it (the cli has a copy), so that the two agree.

A rule is a pattern in parentheses, e.g. ``Bash(git status*)``, in which ``*`` stands for any text. Before it is
compared, a command is taken apart where the shell would, so that ``git status; sudo ls`` is two commands:

- it is denied if a rule denies any of them;
- it is allowed without asking only if the rules allow it, and it is a single command, without any character with which
  the shell would run or write something else;
- otherwise the person is asked.
"""

import fnmatch
import re

from smarter.apps.frontoffice.appbuilder.assistant.permissions import (
    RULE,
    Decision,
    PermissionRules,
)

BASH = "Bash"
"""The tool's name in the rules."""

# each of these ends a command, starts another one inside it, or writes its output to a file: ; & | < > ( ) { } ` $ and a
# new line.
SHELL_CHARACTERS = re.compile(r"[;&|<>(){}`$\n\r]")
"""The characters with which one command line does more than one thing."""

# git's options that write a file, or run another program: --output, --ext-diff, --upload-pack, --exec and -c.
GIT_ESCAPES = re.compile(r"(?:^|\s)(?:--output|--ext-diff|--textconv|--upload-pack|--exec|-c|-O)")
"""The options with which a git command that only reads could do something else."""


def pattern_matches(rule: str, command: str) -> bool:
    """
    Return whether a rule is about a command.

    :param rule: The rule, e.g. ``Bash(git status*)``, or ``Bash`` for every command.
    :param command: A single command.
    :returns: True if the rule's pattern matches the whole command.
    """
    if rule == BASH:
        return True
    parts = RULE.match(rule)
    if parts is None or parts.group(1) != BASH:
        return False
    # Claude Code also writes "git status:*" for "git status" and anything after it.
    pattern = parts.group(2).replace(":*", "*")
    # fnmatch reads "[" and "?" as patterns too, and a rule means them as they are.
    literal = pattern.replace("[", "[[]").replace("?", "[?]")
    return fnmatch.fnmatchcase(command, literal)


def single_commands(command: str) -> list[str]:
    """
    Take a command line apart where the shell would.

    :param command: The command line.
    :returns: Its commands, with their spaces made single.
    """
    commands = []
    for part in SHELL_CHARACTERS.split(command):
        words = " ".join(part.split())
        if words:
            commands.append(words)
    return commands


def is_plain(command: str) -> bool:
    """
    Return whether a command line does one thing, which its first words say.

    :param command: The command line.
    :returns: False if the shell could do anything else with it.
    """
    if SHELL_CHARACTERS.search(command):
        return False
    return not GIT_ESCAPES.search(command)


def decide_command(rules: PermissionRules, command: str) -> Decision:
    """
    Return what the rules say of a command.

    :param rules: The project's permissions.
    :param command: The command line.
    :returns: The decision, which is ``ask`` for whatever no rule names.
    """
    commands = single_commands(command)
    for rule in rules.deny:
        if any(pattern_matches(rule, single) for single in commands):
            return "deny"
    if not is_plain(command) or len(commands) != 1:
        return "ask"
    if any(pattern_matches(rule, commands[0]) for rule in rules.ask):
        return "ask"
    if any(pattern_matches(rule, commands[0]) for rule in rules.allow):
        return "allow"
    return "ask"


__all__ = ["decide_command"]
