"""
What an AI agent may do in a project, as its ``.claude/settings.local.json`` says.

Claude Code reads the same file in a clone of the repository. On the platform App Builder runs no command, so here the
file decides which of the project's files it may read and write. Its rules for ``Bash`` apply once a folder is connected.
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

# a tool's name, then a pattern in parentheses: "Edit(skills/**)" gives "Edit" and "skills/**".
RULE = re.compile(r"^(\w+)\((.*)\)$")


class PermissionRules(BaseModel):
    """The ``permissions`` of the file. Claude Code has other settings there, which App Builder doesn't use."""

    model_config = ConfigDict(extra="ignore")

    allow: list[str] = Field(default_factory=list)
    ask: list[str] = Field(default_factory=list)
    deny: list[str] = Field(default_factory=list)


class PermissionSettings(BaseModel):
    """The file."""

    model_config = ConfigDict(extra="ignore")

    permissions: PermissionRules = Field(default_factory=PermissionRules)


def matches(rule: str, tool: FileTool, path: str) -> bool:
    """
    Return whether a rule is about a file.

    :param rule: The rule, e.g. ``Edit(skills/**)``, or ``Edit`` for every file.
    :param tool: What would be done with the file.
    :param path: The file's path in the repository.
    :returns: True if the rule names the tool, and its pattern, in the form of a ``.gitignore``'s, matches the path.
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
    """The rules of one project."""

    rules: PermissionRules = field(default_factory=PermissionRules)

    @classmethod
    def from_json(cls, text: str) -> "Permissions":
        """
        Read the rules from the file's text.

        :param text: The text of ``.claude/settings.local.json``, or empty.
        :returns: The rules. Without a valid file there are none, and everything is asked.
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
        Return what the rules say of a file. As in Claude Code, ``deny`` outranks ``ask``, which outranks ``allow``.

        :param tool: ``Read`` or ``Edit``, which covers writing and deleting.
        :param path: The file's path in the repository.
        :returns: The decision, which is ``ask`` for whatever no rule names.
        """
        if any(matches(rule, tool, path) for rule in self.rules.deny):
            return "deny"
        if any(matches(rule, tool, path) for rule in self.rules.ask):
            return "ask"
        if any(matches(rule, tool, path) for rule in self.rules.allow):
            return "allow"
        return "ask"


__all__ = ["Decision", "FileTool", "PermissionRules", "Permissions", "matches"]
