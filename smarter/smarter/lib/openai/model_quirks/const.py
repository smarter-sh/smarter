"""
The names of request parameters, and the texts by which an error message of OpenAI's api is recognized.

If a model rejects a parameter, the api doesn't always identify the parameter in a separate field of the response, but
only in the message. The patterns in this module extract it. The messages are quoted verbatim, so they become
ineffective if OpenAI changes the wording. The live vendor tests detect such changes.

:mod:`smarter.lib.openai.model_quirks.errors` applies the patterns.
"""

import re

REASONING_EFFORT_KEY = "reasoning_effort"
"""The parameter that determines how long a reasoning model thinks before it responds."""

REASONING_EFFORT_NONE = "none"
"""The value of reasoning_effort with which a reasoning model responds without reasoning."""

TEMPERATURE_KEY = "temperature"
"""The parameter that determines how much the responses vary."""

TOOLS_KEY = "tools"
"""The parameter that contains the definitions of the tools."""

TOOL_CHOICE_KEY = "tool_choice"
"""The parameter that determines whether the model may, must or must not call a tool."""

PARALLEL_TOOL_CALLS_KEY = "parallel_tool_calls"
"""The parameter that permits the model to call several tools at once."""

TOOL_KEYS = (TOOLS_KEY, TOOL_CHOICE_KEY, PARALLEL_TOOL_CALLS_KEY)
"""The parameters that must be omitted if a model doesn't support tools."""

ARGUMENT_REJECTED_PATTERN = re.compile(r"request argument supplied: (\w+)")
"""
Matches the message for a rejected parameter that the error's ``param`` doesn't identify.

Examples are "Model incompatible request argument supplied: temperature" and "Unrecognized request argument supplied:
reasoning_effort".
"""
SUPPORTED_VALUES_MARKER = "Supported values are:"
"""The text that precedes the list of supported values in the message for an unsupported value."""
QUOTED_VALUE_PATTERN = re.compile(r"'([A-Za-z0-9_-]+)'")
"""Matches a value in single quotes, e.g. each value in the list of supported values."""

TOOLS_REQUIRE_NO_REASONING_MESSAGE = "Function tools with reasoning_effort are not supported"
"""The message for a request with tools to a model that supports them only with a reasoning_effort of 'none'."""
UNRECOGNIZED_REASONING_EFFORT_MESSAGE = "Unrecognized request argument supplied: reasoning_effort"
"""The message for a request with reasoning_effort to a model without reasoning."""
TOOLS_REJECTED_MESSAGE = "tools is not supported in this model"
"""The message, with status 404, for a request with tools to a model without function calling, e.g. gpt-5-search-api."""


__all__ = [
    "ARGUMENT_REJECTED_PATTERN",
    "PARALLEL_TOOL_CALLS_KEY",
    "QUOTED_VALUE_PATTERN",
    "REASONING_EFFORT_KEY",
    "REASONING_EFFORT_NONE",
    "SUPPORTED_VALUES_MARKER",
    "TEMPERATURE_KEY",
    "TOOLS_KEY",
    "TOOLS_REJECTED_MESSAGE",
    "TOOLS_REQUIRE_NO_REASONING_MESSAGE",
    "TOOL_CHOICE_KEY",
    "TOOL_KEYS",
    "UNRECOGNIZED_REASONING_EFFORT_MESSAGE",
]
