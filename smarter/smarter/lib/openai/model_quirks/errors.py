"""
Determine from an error response which request parameter a model rejected.

New models often accept different parameters than their predecessors, and are available before
:mod:`~smarter.lib.openai.model_capabilities` describes them. If a request fails for this reason, the caller uses this
module to find the parameter, removes it, and sends the request again, so that the user receives a response. It also
logs the finding, so that the model can be added to :mod:`~smarter.lib.openai.model_quirks.known_models`.
"""

from typing import Optional

import openai

from .const import (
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
    Return the message of an error response.

    :param error: The error response.
    :returns: The message of the error object in the response body, or, if there is none, that of the exception.
    """
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        message = body.get("message")
        if isinstance(message, str):
            return message
    return str(error)


def supported_reasoning_efforts(error: openai.APIStatusError) -> Optional[tuple[str, ...]]:
    """
    Return the values of reasoning_effort that a model supports, according to an error response.

    :param error: The error response.
    :returns: The supported values, or an empty tuple if the model rejects the parameter. None if the error doesn't
        concern the value of reasoning_effort.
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
    Return whether a model rejected the tools of a request because of its reasoning effort.

    Such a request succeeds with a reasoning_effort of 'none'.

    :param error: The error response.
    :returns: True for e.g. "Function tools with reasoning_effort are not supported for gpt-6-luna".
    """
    message = error_message(error)
    rejected = TOOLS_REQUIRE_NO_REASONING_MESSAGE in message
    return rejected


def rejected_parameter(error: openai.APIStatusError) -> Optional[str]:
    """
    Return the name of the request parameter that a model rejected.

    Most errors identify it in ``param``. Others mention it only in the message, e.g. "Model incompatible request
    argument supplied: temperature" and "tools is not supported in this model".

    :param error: The error response.
    :returns: The name of the parameter, e.g. ``temperature``, or None if the error doesn't identify one.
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
