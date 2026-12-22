"""
Read the vendor's error responses: what a model rejected, so that the caller can learn it.

When a model rejects a request, the caller retries without what it rejected, and adds the model to the set of
:mod:`.known_models` that says so, so that the next request to it is right the first time. These functions tell the
caller which it was, from an ``openai.APIStatusError``:

- :func:`rejected_parameter`: the parameter that was rejected, e.g. ``temperature``, from the error's ``param``, or,
  when the vendor leaves that out, from its message;
- :func:`supported_reasoning_efforts`: the reasoning_effort values that the model accepts, which the vendor lists
  when it rejects one, or an empty tuple for a model that doesn't reason;
- :func:`rejects_tools_at_reasoning_effort`: whether the model rejected the request's tools because of its
  reasoning effort, which is fixed by setting reasoning_effort to 'none', not by removing the tools.

:func:`error_message` returns the text that the others read: the message of the response's error object, which is
the vendor's own wording, or else the exception's. Every message that they look for is in :mod:`~smarter.lib.openai.model_quirks.const`.
"""

from typing import Optional

import openai

from smarter.lib.openai.model_quirks.const import (
    ARGUMENT_REJECTED_PATTERN,
    QUOTED_VALUE_PATTERN,
    REASONING_EFFORT_KEY,
    SUPPORTED_VALUES_MARKER,
    TOOLS_KEY,
    TOOLS_REJECTED_MESSAGE,
    TOOLS_REQUIRE_NO_REASONING_MESSAGE,
    UNRECOGNIZED_REASONING_EFFORT_MESSAGE,
)


def error_message(error: openai.APIStatusError) -> str:
    """
    The message of an LLM provider's error response.

    :param error: The provider's error response.
    :type error: openai.APIStatusError
    :returns: The message of the response's error object, or else the exception's own message.
    :rtype: str
    """
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        message = body.get("message")
        if isinstance(message, str):
            return message
    return str(error)


def supported_reasoning_efforts(error: openai.APIStatusError) -> Optional[tuple[str, ...]]:
    """
    The reasoning efforts that a model supports, from the vendor's rejection of the request's reasoning_effort.

    :param error: The provider's error response.
    :type error: openai.APIStatusError
    :returns: The supported values, an empty tuple when the model doesn't reason, or None when the error
        is not about the value of reasoning_effort, e.g. because the model rejects tools at that effort.
    :rtype: Optional[tuple[str, ...]]
    """
    message = error_message(error)
    if UNRECOGNIZED_REASONING_EFFORT_MESSAGE in message:
        return ()
    if REASONING_EFFORT_KEY not in message:
        return None
    if SUPPORTED_VALUES_MARKER not in message:
        return None
    listed = message.split(SUPPORTED_VALUES_MARKER, 1)[1]
    values = QUOTED_VALUE_PATTERN.findall(listed)
    supported = tuple(values)
    return supported


def rejects_tools_at_reasoning_effort(error: openai.APIStatusError) -> bool:
    """
    Whether the vendor rejected a request's function tools because of its reasoning effort.

    :param error: The provider's error response.
    :type error: openai.APIStatusError
    :returns: True for e.g. "Function tools with reasoning_effort are not supported for gpt-6-luna".
    :rtype: bool
    """
    message = error_message(error)
    rejected = TOOLS_REQUIRE_NO_REASONING_MESSAGE in message
    return rejected


def rejected_parameter(error: openai.APIStatusError) -> Optional[str]:
    """
    The request parameter that an LLM provider's error response rejected, if it names one.

    OpenAI names it as the error's ``param`` for most rejections, e.g. an unsupported temperature
    value. Some rejections only name it in the message, with no param, e.g. the search models'
    "Model incompatible request argument supplied: temperature", and their 404 for a request with
    tools, "tools is not supported in this model".

    :param error: The provider's error response.
    :type error: openai.APIStatusError
    :returns: The rejected parameter, e.g. ``temperature``, or None if the error names none.
    :rtype: Optional[str]
    """
    param = getattr(error, "param", None)
    if param:
        return str(param)
    message = str(error)
    if TOOLS_REJECTED_MESSAGE in message:
        return TOOLS_KEY
    match = ARGUMENT_REJECTED_PATTERN.search(message)
    if match is None:
        return None
    parameter = match.group(1)
    return parameter


__all__ = [
    "error_message",
    "rejected_parameter",
    "rejects_tools_at_reasoning_effort",
    "supported_reasoning_efforts",
]
