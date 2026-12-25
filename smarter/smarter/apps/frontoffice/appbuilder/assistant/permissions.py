"""
The permission rules of a project, as defined in its ``.claude/settings.local.json``.

Claude Code enforces the same file in a clone of the repository. This module evaluates the ``Read`` and ``Edit`` rules,
which determine the project files that App Builder may access. The platform itself never runs commands, so the ``Bash``
rules apply only while a folder is connected (:mod:`smarter.apps.frontoffice.appbuilder.folder.commands`).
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


class PermissionRules(BaseModel):
    """
    The ``permissions`` object of the settings file.

    Claude Code defines further settings, which App Builder ignores.
    """

    model_config = ConfigDict(extra="ignore")

    allow: list[str] = Field(default_factory=list)
    ask: list[str] = Field(default_factory=list)
    deny: list[str] = Field(default_factory=list)


class PermissionSettings(BaseModel):
    """The settings file."""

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
    """The permission rules of a project."""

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
