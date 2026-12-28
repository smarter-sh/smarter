"""
Describes tool calls for log entries, without the text of anyone's conversation.

A tool call's arguments and response come from people's conversations, or go into them, so the receivers of tool call
signals log names and lengths only. The urls and database values that an error message quotes are shortened with
:func:`~smarter.common.utils.mask_url_paths` and :func:`~smarter.common.utils.mask_quoted_values`.
"""

from typing import Any

from smarter.lib import json


def response_characters(response) -> int:
    """
    Return the length of a tool call's response: of its text, or else of its JSON.

    :param response: The response, or None.
    :returns: The number of characters, 0 for None.
    """
    if response is None:
        return 0
    if isinstance(response, str):
        return len(response)
    return len(json.dumps(response))


def argument_lengths(arguments: Any) -> str:
    """
    Name the arguments of a tool call, each with the length of its value, for a log entry.

    The values come from people's conversations, and one of them can be a whole file, so a log entry
    describes them by their lengths, e.g. ``path (5 characters), content (600000 characters)``.

    :param arguments: The arguments that the LLM called the tool with, by name.
    :returns: The names and lengths, or ``none``.
    """
    if not arguments:
        return "none"
    if not isinstance(arguments, dict):
        return f"{response_characters(arguments)} characters"
    described = []
    for name, value in arguments.items():
        characters = response_characters(value)
        described.append(f"{name} ({characters} characters)")
    return ", ".join(described)
