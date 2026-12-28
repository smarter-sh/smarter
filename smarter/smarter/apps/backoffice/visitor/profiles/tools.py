"""
Which of a tool call's parameters are tastes, and so belong in a profile.

When the LLM calls a tool to write an answer, its parameters can say what the person likes: an image generator's
``style: watercolor``, a search's ``safe: true``, a count of results. A like or a dislike of the answer then counts for
the trait ``tool:<function>:<parameter>`` (:func:`tool_trait`) with that value. :func:`tool_choices` reads a call's
parameters and keeps those whose value names a choice (:func:`rankable_value`): a boolean, a small number, or a short
lower-cased word or phrase. Free text, such as a search query, says what the person asked for rather than what they
like; and an id, a date, an email address or a url isn't a taste at all, and may be personal. Lists and objects are
skipped too.

:func:`is_ranked` decides which tools count. Plugin and extension tools do. An MCP tool counts only when the manifest's
``rankedTools`` names it, because an MCP server can do far more than fetch content, e.g. place an order, and its
parameters are the LLMClient owner's to judge.
"""

import re
from typing import Optional

from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.prompt.models import PromptToolCall
from smarter.lib import json
from smarter.lib.manifest.record_locator import record_locator_prefix

MAXIMUM_CHOICE_LENGTH = 40
"""The longest string that names a choice, e.g. ``watercolor``.

A longer one is free text.
"""

MAXIMUM_CHOICE_WORDS = 3
"""The most words of a string that names a choice, e.g. ``oil painting``.

More words are free text.
"""

MAXIMUM_CHOICE_NUMBER = 100
"""The largest number that names a choice, e.g. how many images.

A larger one is usually an id or a size.
"""

CHOICE_PATTERN = re.compile(r"^[a-z][a-z0-9 _-]*$")
"""A string that names a choice: a letter, then letters, digits, spaces, underscores and hyphens, lower-cased."""

TOOL_TRAIT_PREFIX = "tool"
"""The first part of a tool parameter's trait, ``tool:<function>:<parameter>``."""

MCPCLIENT_LOCATOR_PREFIX = f"{record_locator_prefix(MCPClient)}-"
"""The start of an MCPClient's record locator, which a tool call names when an MCP tool answered it."""


def rankable_value(value: object) -> Optional[str]:
    """
    Return a tool parameter's value as a choice that a profile can count, or None for one that isn't a taste.

    :param value: The value, as the LLM sent it.
    :returns: ``true`` or ``false``, a number from 0 to :data:`MAXIMUM_CHOICE_NUMBER`, or a short lower-cased word or
        phrase, e.g. ``watercolor``. None for free text, an id, a date, an email address, a url, a list or an object.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if 0 <= value <= MAXIMUM_CHOICE_NUMBER:
            return str(value)
        return None
    if not isinstance(value, str):
        return None
    choice = value.strip().lower()
    if len(choice) > MAXIMUM_CHOICE_LENGTH:
        return None
    if len(choice.split()) > MAXIMUM_CHOICE_WORDS:
        return None
    if not CHOICE_PATTERN.match(choice):
        return None
    return choice


def tool_trait(function_name: str, parameter: str) -> str:
    """
    Return the trait of a tool's parameter.

    :param function_name: The tool's function name.
    :param parameter: The parameter's name.
    :returns: ``tool:<function>:<parameter>``, e.g. ``tool:generate_image:style``.
    """
    return f"{TOOL_TRAIT_PREFIX}:{function_name}:{parameter}"


def is_ranked(tool_call: PromptToolCall, ranked_tools: list[str]) -> bool:
    """
    Return whether a tool call's parameters count in a profile.

    :param tool_call: The call.
    :param ranked_tools: The manifest's ``rankedTools``.
    :returns: True for a tool that ``rankedTools`` names, and for every tool but an MCP tool.
    """
    if tool_call.function_name in ranked_tools:
        return True
    return not tool_call.resource_locator.startswith(MCPCLIENT_LOCATOR_PREFIX)


def tool_choices(tool_call: PromptToolCall) -> list[tuple[str, str]]:
    """
    Return the traits and values of a tool call's parameters that name choices.

    :param tool_call: The call.
    :returns: Each parameter's trait and value, e.g. ``("tool:generate_image:style", "watercolor")``.
    """
    try:
        arguments = json.loads(tool_call.function_args or "{}")
    except json.JSONDecodeError:
        return []
    if not isinstance(arguments, dict):
        return []
    choices: list[tuple[str, str]] = []
    for parameter, value in arguments.items():
        choice = rankable_value(value)
        if choice is None:
            continue
        trait = tool_trait(str(tool_call.function_name), str(parameter))
        choices.append((trait, choice))
    return choices


__all__ = [
    "CHOICE_PATTERN",
    "MAXIMUM_CHOICE_LENGTH",
    "MAXIMUM_CHOICE_NUMBER",
    "MAXIMUM_CHOICE_WORDS",
    "MCPCLIENT_LOCATOR_PREFIX",
    "TOOL_TRAIT_PREFIX",
    "is_ranked",
    "rankable_value",
    "tool_choices",
    "tool_trait",
]
