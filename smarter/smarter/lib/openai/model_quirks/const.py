"""
The request keys that the quirks change, and the vendor's messages from which they are learned.

The keys are the names of the chat completions request's parameters, as ``openai.chat.completions.create()`` takes
them: :mod:`~smarter.lib.openai.model_quirks.rules` sets, changes or removes them, e.g. :data:`REASONING_EFFORT_KEY` and :data:`TEMPERATURE_KEY`.
:data:`TOOL_KEYS` are the three keys that go together with a request's tools, so that a request whose tools are
removed loses its tool_choice and parallel_tool_calls too, which the vendor would otherwise reject.

The messages and patterns are how :mod:`~smarter.lib.openai.model_quirks.errors` reads the vendor's error responses, which name the parameter that
they reject in different ways: as the error's ``param``, or only in its text, e.g. "Unrecognized request argument
supplied: reasoning_effort" (:data:`ARGUMENT_REJECTED_PATTERN`), or "Supported values are: 'low', 'medium', 'high'"
(:data:`SUPPORTED_VALUES_MARKER` and :data:`QUOTED_VALUE_PATTERN`). Each message is OpenAI's own, quoted exactly,
because a change in its wording is a change that the live vendor tests must catch.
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
"""OpenAI's message for an argument that a model rejects without naming it as the error's param, e.g.

"Model incompatible request argument supplied: temperature", or "Unrecognized request argument
supplied: reasoning_effort".
"""
SUPPORTED_VALUES_MARKER = "Supported values are:"
"""Where OpenAI's message for an unsupported value, e.g. of reasoning_effort, lists the supported ones."""
QUOTED_VALUE_PATTERN = re.compile(r"'([A-Za-z0-9_-]+)'")
TOOLS_REQUIRE_NO_REASONING_MESSAGE = "Function tools with reasoning_effort are not supported"
"""OpenAI's message for a request with tools to a model that uses them only with reasoning_effort 'none'."""
UNRECOGNIZED_REASONING_EFFORT_MESSAGE = "Unrecognized request argument supplied: reasoning_effort"
"""OpenAI's message for a request with reasoning_effort to a model that doesn't reason."""
TOOLS_REJECTED_MESSAGE = "tools is not supported in this model"
"""OpenAI's message, with a 404, for a request with tools to a model that has no function calling, e.g. gpt-5-search-api."""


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
