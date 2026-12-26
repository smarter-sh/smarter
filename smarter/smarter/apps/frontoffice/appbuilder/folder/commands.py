"""
Evaluate a shell command against a project's permission rules.

The CLI makes the authoritative decision, using the file on the user's computer. The platform applies the same algorithm
to its copy of the rules, only to determine whether to request the user's approval in the chat before it sends a
command. To keep the two implementations consistent, the tests of both use ``data/command-permissions.json``, which
lists commands with their expected decisions. The CLI's repository contains a copy of that file.

A rule is a pattern in parentheses, e.g. ``Bash(git status*)``, in which ``*`` matches any text. The command line is
first split at shell operators, so that ``git status; sudo ls`` is evaluated as two commands:

- It is denied if any of its commands matches a ``deny`` rule.
- It is allowed without approval only if it is a single command that matches an ``allow`` rule and no ``ask`` rule, and
  contains neither shell operators nor git options that could write a file or run another program.
- Otherwise, the user's approval is required.
"""

import fnmatch
import re

from smarter.apps.frontoffice.appbuilder.assistant.permissions import (
    RULE,
    Decision,
    PermissionRules,
)

BASH = "Bash"
"""The name of the shell tool in permission rules."""

# the operators ; & | < > ( ) { } ` $ and line breaks, which end a command, start a nested one, or redirect input or
# output.
SHELL_CHARACTERS = re.compile(r"[;&|<>(){}`$\n\r]")
"""Matches the shell characters that chain commands, substitute their output, or redirect it."""

# --output, --ext-diff, --textconv, --upload-pack, --exec, -c and -O.
GIT_ESCAPES = re.compile(r"(?:^|\s)(?:--output|--ext-diff|--textconv|--upload-pack|--exec|-c|-O)")
"""Matches git options that can make an otherwise read-only git command write a file or run another program."""


def pattern_matches(rule: str, command: str) -> bool:
    """
    Return whether a rule matches a command.

    :param rule: The rule, e.g. ``Bash(git status*)``, or ``Bash``, which matches every command.
    :param command: A single command, without shell operators.
    :returns: True if the rule's pattern matches the entire command.
    """
    if rule == BASH:
        return True
    parts = RULE.match(rule)
    if parts is None or parts.group(1) != BASH:
        return False
    # Claude Code also accepts "git status:*", which matches "git status" followed by any text.
    pattern = parts.group(2).replace(":*", "*")
    # escape "[" and "?", which are wildcards in fnmatch but literals in a rule.
    literal = pattern.replace("[", "[[]").replace("?", "[?]")
    return fnmatch.fnmatchcase(command, literal)


def single_commands(command: str) -> list[str]:
    """
    Split a command line into its individual commands, at shell operators.

    :param command: The command line.
    :returns: The commands, with each run of whitespace replaced by a single space.
    """
    commands = []
    for part in SHELL_CHARACTERS.split(command):
        words = " ".join(part.split())
        if words:
            commands.append(words)
    return commands


def is_plain(command: str) -> bool:
    """
    Return whether a command line is a single command without side effects that its leading words do not reveal.

    :param command: The command line.
    :returns: False if it contains a character in :data:`SHELL_CHARACTERS` or an option in :data:`GIT_ESCAPES`.
    """
    if SHELL_CHARACTERS.search(command):
        return False
    return not GIT_ESCAPES.search(command)


def decide_command(rules: PermissionRules, command: str) -> Decision:
    """
    Return the decision of the permission rules for a command line.

    :param rules: The project's permission rules.
    :param command: The command line.
    :returns: The decision, which is ``ask`` if no rule matches.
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
