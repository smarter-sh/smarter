"""
The summary of a visitor's profile that the LLM reads: what they liked and disliked, and the tool choices they favored.

The harness adds it to the system message of each request to the LLM, without saving it in the conversation's history,
so it reflects the profile as it is when the prompt runs (see the harness's ``openai_messages``). The LLM is told to let
it shape answers where the request leaves room, and never to mention it: a person who asked for a formal letter gets a
formal letter, whatever they liked before.

It has two parts:

- **Content**: for each label of the fixed vocabulary, e.g. ``tone`` or ``image style``, the values that the visitor
  leaned toward, and those they leaned away from, at most :data:`MAXIMUM_VALUES_PER_TRAIT` each, strongest first. A
  value counts once its likes and dislikes differ by :data:`MINIMUM_LEAN` or more. The ``site`` label is left out: it
  ranks image search results (:mod:`~smarter.apps.backoffice.visitor.personalization.images`), and an LLM can't act on
  it.
- **Tool choices**: for each tool parameter that the visitor leaned on, the choice to favor or avoid, worded as advice,
  so that the person's own request always wins. At most :data:`MAXIMUM_TOOL_HINTS`.

Everything in the summary is checked again here, before it reaches a prompt: a content label and its value must be in
:mod:`~smarter.apps.backoffice.visitor.dossiers.vocabulary`, a tool's function and parameter must be identifiers, and a
tool's value must be a choice as :func:`~smarter.apps.backoffice.visitor.profiles.tools.rankable_value` defines one. A
profile is built from what an LLM said, and this is the second of two checks that keep words from content out of the
prompt.
"""

import re
from typing import Optional

from smarter.apps.backoffice.visitor.dossiers.vocabulary import (
    CHART_KINDS,
    IMAGE_LABELS,
    TEXT_LABELS,
)
from smarter.apps.backoffice.visitor.profiles.tools import (
    TOOL_TRAIT_PREFIX,
    rankable_value,
)

from .context import Preference, VisitorProfile

MINIMUM_LEAN = 1
"""How far a value's likes and dislikes must differ before the summary mentions it."""

MAXIMUM_VALUES_PER_TRAIT = 2
"""The most values of one label that the summary names as liked, and as disliked."""

MAXIMUM_TOOL_HINTS = 5
"""The most tool choices that the summary names."""

IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
"""A tool's function name or a parameter's name: a letter or underscore, then letters, digits and underscores."""

INTRODUCTION = (
    "This person agreed to let this assistant remember what they liked and disliked in its earlier answers. Let it "
    "shape your answer where their request leaves room, and never mention it."
)
"""The first line of the summary, which tells the LLM what the rest is and how to use it."""

TOOL_INTRODUCTION = "When you call these tools, favor these choices unless the person asks for something else:"
"""The line before the tool choices, which keeps them advice."""


def content_label(trait: str) -> Optional[str]:
    """
    Return how the summary names a content trait, or None for one that isn't in the vocabulary.

    :param trait: The trait, e.g. ``reading_level`` or ``style``.
    :returns: Its words, e.g. ``reading level``, ``image style`` or ``chart``.
    """
    if trait in TEXT_LABELS:
        return trait.replace("_", " ")
    if trait in IMAGE_LABELS:
        return f"image {trait}"
    if trait == "chart":
        return "chart"
    return None


def is_known_value(trait: str, value: str) -> bool:
    """
    Return whether a content trait's value is one of the vocabulary's.

    :param trait: The trait.
    :param value: Its value.
    :returns: True if the vocabulary lists the value for the trait.
    """
    if trait in TEXT_LABELS:
        return value in TEXT_LABELS[trait]
    if trait in IMAGE_LABELS:
        return value in IMAGE_LABELS[trait]
    if trait == "chart":
        return value in CHART_KINDS.values() or value == "other"
    return False


def tool_parts(trait: str) -> Optional[tuple[str, str]]:
    """
    Return the function and parameter of a tool trait, if both are identifiers.

    :param trait: The trait, ``tool:<function>:<parameter>``.
    :returns: The function's and the parameter's names, or None for any other trait.
    """
    parts = trait.split(":")
    if len(parts) != 3 or parts[0] != TOOL_TRAIT_PREFIX:
        return None
    function_name = parts[1]
    parameter = parts[2]
    if not IDENTIFIER_PATTERN.match(function_name):
        return None
    if not IDENTIFIER_PATTERN.match(parameter):
        return None
    return function_name, parameter


def leaning(preferences: list[Preference], toward: bool) -> list[Preference]:
    """
    Return the preferences that lean one way far enough to mention, strongest first.

    :param preferences: The preferences.
    :param toward: True for the values liked more than disliked, False for the others.
    :returns: The preferences, ordered by how far they lean, then by how often they were voted on.
    """
    chosen: list[Preference] = []
    for preference in preferences:
        lean = preference.net if toward else -preference.net
        if lean >= MINIMUM_LEAN:
            chosen.append(preference)
    chosen.sort(key=lambda preference: (abs(preference.net), preference.likes + preference.dislikes), reverse=True)
    return chosen


def content_lines(profile: VisitorProfile) -> list[str]:
    """
    Return the summary's lines about content: the labels' values that the visitor liked and disliked.

    :param profile: The visitor's profile.
    :returns: Up to two lines, ``They liked: ...`` and ``They disliked: ...``.
    """
    by_trait: dict[str, list[Preference]] = {}
    for preference in profile.preferences:
        if content_label(preference.trait) is None:
            continue
        if not is_known_value(preference.trait, preference.value):
            continue
        by_trait.setdefault(preference.trait, []).append(preference)
    lines: list[str] = []
    for toward, heading in ((True, "They liked"), (False, "They disliked")):
        phrases: list[str] = []
        for trait in sorted(by_trait):
            values = leaning(by_trait[trait], toward)[:MAXIMUM_VALUES_PER_TRAIT]
            if not values:
                continue
            words = " or ".join(value.value.replace("_", " ") for value in values)
            phrases.append(f"{content_label(trait)} {words}")
        if phrases:
            lines.append(f"- {heading}: {'; '.join(phrases)}.")
    return lines


def tool_lines(profile: VisitorProfile) -> list[str]:
    """
    Return the summary's lines about tools: the choices to favor, and those to avoid.

    :param profile: The visitor's profile.
    :returns: One line per choice, strongest first, at most :data:`MAXIMUM_TOOL_HINTS`.
    """
    tool_preferences: list[Preference] = []
    for preference in profile.preferences:
        if tool_parts(preference.trait) is None:
            continue
        if rankable_value(preference.value) != preference.value:
            continue
        if abs(preference.net) < MINIMUM_LEAN:
            continue
        tool_preferences.append(preference)
    tool_preferences.sort(key=lambda preference: abs(preference.net), reverse=True)
    lines: list[str] = []
    for preference in tool_preferences[:MAXIMUM_TOOL_HINTS]:
        parts = tool_parts(preference.trait)
        assert parts is not None
        function_name, parameter = parts
        verb = "favor" if preference.net > 0 else "avoid"
        lines.append(f"- {function_name}: {verb} {parameter} = {preference.value}")
    return lines


def profile_summary(profile: Optional[VisitorProfile]) -> Optional[str]:
    """
    Return the summary of a visitor's profile for the system prompt.

    :param profile: The profile, or None.
    :returns: The summary, or None when the profile has nothing to say yet.
    """
    if profile is None:
        return None
    contents = content_lines(profile)
    tools = tool_lines(profile)
    if not contents and not tools:
        return None
    lines = [INTRODUCTION, *contents]
    if tools:
        lines.append(TOOL_INTRODUCTION)
        lines.extend(tools)
    summary = "\n".join(lines)
    return summary


__all__ = [
    "INTRODUCTION",
    "MAXIMUM_TOOL_HINTS",
    "MAXIMUM_VALUES_PER_TRAIT",
    "MINIMUM_LEAN",
    "TOOL_INTRODUCTION",
    "content_label",
    "content_lines",
    "is_known_value",
    "profile_summary",
    "tool_lines",
    "tool_parts",
]
