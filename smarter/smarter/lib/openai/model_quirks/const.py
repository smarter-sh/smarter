"""
Names of request parameters, and patterns that match the error messages of OpenAI's api.

The error messages are quoted verbatim. The live vendor tests detect changes in their wording.
"""

import re

REASONING_EFFORT_KEY = "reasoning_effort"
REASONING_EFFORT_NONE = "none"
TEMPERATURE_KEY = "temperature"
TOOLS_KEY = "tools"
TOOL_CHOICE_KEY = "tool_choice"
PARALLEL_TOOL_CALLS_KEY = "parallel_tool_calls"
TOOL_KEYS = (TOOLS_KEY, TOOL_CHOICE_KEY, PARALLEL_TOOL_CALLS_KEY)

ARGUMENT_REJECTED_PATTERN = re.compile(r"request argument supplied: (\w+)")
"""
Matches the message for a rejected parameter that the error's ``param`` doesn't identify.

Examples are "Model incompatible request argument supplied: temperature" and "Unrecognized request argument supplied:
reasoning_effort".
"""
SUPPORTED_VALUES_MARKER = "Supported values are:"
"""The text that precedes the list of supported values in the message for an unsupported value."""
QUOTED_VALUE_PATTERN = re.compile(r"'([A-Za-z0-9_-]+)'")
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
