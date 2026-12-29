"""
Permissions: which of the app's files App Builder may read and change.

The user decides which of the app's files App Builder may read and change. The user's rules are in one of the project's files,
``.claude/settings.local.json``, which contains three lists of rules:

- ``allow``: App Builder reads or changes the file without asking.
- ``ask``: App Builder asks the user for approval first.
- ``deny``: Smarter rejects the operation.

A rule consists of an operation and a file pattern in ``.gitignore`` syntax. ``Read(skills/**)`` applies to reading any file in the
``skills`` folder. ``Edit(skills/**)`` applies to creating, changing or deleting any file in the ``skills`` folder.

The format of the rules is Claude Code's. A user who opens the project in Claude Code therefore has the same rules there.

**How it works**

:meth:`Permissions.from_json` parses ``.claude/settings.local.json``. :meth:`Permissions.decide` then takes an operation and the path of
a file, and returns ``allow``, ``ask`` or ``deny``. If rules from more than one list match the file, ``deny`` takes precedence over
``ask``, and ``ask`` takes precedence over ``allow``. If no rule matches the file, the decision is ``ask``. For example:

.. code-block:: python

   text = '{"permissions": {"allow": ["Edit(src/**)"], "deny": ["Edit(src/core/secrets/**)"]}}'
   permissions = Permissions.from_json(text)

   permissions.decide("Edit", "src/frontoffice/llm-clients/clinic-front-desk.yaml")  # "allow"
   permissions.decide("Edit", "src/core/secrets/clinic.yaml")  # "deny", which takes precedence over "allow"
   permissions.decide("Edit", "README.md")  # "ask", because no rule matches README.md

``.claude/settings.local.json`` can also contain ``Bash`` rules, which control the commands that App Builder may run on the user's
computer. :mod:`smarter.apps.frontoffice.appbuilder.folder.commands` evaluates the ``Bash`` rules.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

import pathspec
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

Decision = Literal["allow", "ask", "deny"]
FileTool = Literal["Read", "Edit"]

# group 1 is the tool's name, and group 2 is the pattern in parentheses: "Edit" and "skills/**" in "Edit(skills/**)".
RULE = re.compile(r"^(\w+)\((.*)\)$")
"""The syntax of a rule: the name of a tool, followed by a pattern in parentheses."""


class PermissionRules(BaseModel):
    """
    The rules that say what App Builder may do with the app's files, and in the user's folder, without asking the user.

    The rules are the ``allow``, ``ask`` and ``deny`` lists in the ``permissions`` object of
    ``.claude/settings.local.json``, a file that Claude Code reads too. App Builder ignores the other settings that
    Claude Code defines for the object. While a folder is connected, the CLI also sends the rules on the user's computer
    with each ``SyncRequest``.

    Each rule names a tool and a pattern, such as ``Edit(skills/**)`` for files or ``Bash(git status*)`` for commands.

    - ``allow``: what App Builder may do without asking.
    - ``ask``: what needs the user's approval each time. So does anything that no rule matches.
    - ``deny``: what App Builder may never do, even with the user's approval.

    If several rules match, ``deny`` takes precedence over ``ask``, and ``ask`` over ``allow``.
    """

    model_config = ConfigDict(extra="ignore")

    allow: list[str] = Field(default_factory=list)
    ask: list[str] = Field(default_factory=list)
    deny: list[str] = Field(default_factory=list)


class PermissionSettings(BaseModel):
    """
    The contents of ``.claude/settings.local.json``, of which App Builder reads only the ``permissions`` object.

    :meth:`Permissions.from_json` parses the file with this model, and keeps the :class:`PermissionRules`. The file also
    configures Claude Code, so it may contain other settings, such as ``env``, which are ignored rather than rejected. A
    file without a ``permissions`` object has no rules, and App Builder must then ask the user before each operation.
    """

    model_config = ConfigDict(extra="ignore")

    permissions: PermissionRules = Field(default_factory=PermissionRules)


def matches(rule: str, tool: FileTool, path: str) -> bool:
    """
    Return whether a rule applies to an operation on a file.

    :param rule: The rule, e.g. ``Edit(skills/**)``, or ``Edit`` alone, which applies to every file.
    :param tool: The operation.
    :param path: The file's path in the repository.
    :returns: True if the rule is for the given operation and its pattern, which uses ``.gitignore`` syntax, matches the
        path.
    """
    if rule == tool:
        return True
    parts = RULE.match(rule)
    if parts is None or parts.group(1) != tool:
        return False
    pattern = parts.group(2).removeprefix("./")
    spec = pathspec.PathSpec.from_lines("gitignore", [pattern])
    return spec.match_file(path)


@dataclass(frozen=True)
class Permissions:
    """
    The permission rules of a project, and the decisions that follow from them.

    If ``.claude/settings.local.json`` is missing or invalid, :meth:`decide` returns ``ask`` for every file, so App Builder has to
    ask the user for approval each time.
    """

    rules: PermissionRules = field(default_factory=PermissionRules)

    @classmethod
    def from_json(cls, text: str) -> "Permissions":
        """
        Parse the permission rules.

        :param text: The text of ``.claude/settings.local.json``, or an empty string if the file does not exist.
        :returns: The rules. If the file is missing or invalid, there are none, so every operation requires the user's
            approval.
        """
        if not text:
            return cls()
        try:
            settings = PermissionSettings.model_validate_json(text)
        except ValidationError as e:
            logger.warning("the permissions can't be read: %s errors", e.error_count())
            return cls()
        return cls(rules=settings.permissions)

    def decide(self, tool: FileTool, path: str) -> Decision:
        """
        Evaluate the rules for an operation on a file.

        As in Claude Code, ``deny`` takes precedence over ``ask``, which takes precedence over ``allow``.

        :param tool: The operation: ``Read``, or ``Edit``, which also covers creating and deleting files.
        :param path: The file's path in the repository.
        :returns: The decision, which is ``ask`` if no rule applies.
        """
        if any(matches(rule, tool, path) for rule in self.rules.deny):
            return "deny"
        if any(matches(rule, tool, path) for rule in self.rules.ask):
            return "ask"
        if any(matches(rule, tool, path) for rule in self.rules.allow):
            return "allow"
        return "ask"


__all__ = ["Decision", "FileTool", "PermissionRules", "Permissions", "matches"]
