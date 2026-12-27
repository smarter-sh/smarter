"""
Command permissions: how Smarter determines whether App Builder may run a command in the user's folder.

App Builder can run commands in a connected folder. Some commands, such as ``git status``, are harmless, and others
could destroy the user's work. The folder's permission rules say which commands App Builder may run without approval,
and which commands App Builder may never run.

A rule is a pattern in parentheses, such as ``Bash(git status*)``, in which ``*`` matches any text. Each rule belongs to
one of three lists: ``allow``, ``ask`` or ``deny``.

**How it works**

:func:`decide_command` compares a command line with the rules. A harmful command can hide behind a harmless one, as in
``git status; sudo ls``. :func:`single_commands` therefore splits the command line at shell operators first. The
decision is:

- ``deny``, if any of the commands matches a ``deny`` rule.
- ``allow``, if the command line is a single command that matches an ``allow`` rule and no ``ask`` rule.
  :func:`is_plain` ensures that the command contains neither shell operators nor git options that could write a file or
  run another program.
- ``ask`` in every other case, so that the user decides.

For example:

.. code-block:: python

   rules = PermissionRules(allow=["Bash(git status*)"], deny=["Bash(sudo *)"])

   decide_command(rules, "git status --short")  # "allow"
   decide_command(rules, "git status; sudo ls")  # "deny", because of the second command
   decide_command(rules, "git status > status.txt")  # "ask", because the command writes a file
   decide_command(rules, "npm install")  # "ask", because no rule matches

**The final decision**

The CLI makes the final decision, with the rules on the user's computer. The platform applies the same algorithm to its
own copy of the rules, to determine whether to request the user's approval in the chat before it sends the command. The
tests of both implementations use ``data/command-permissions.json``, a list of commands with their expected decisions,
so that the two remain consistent. The CLI's repository contains a copy of the file.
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
