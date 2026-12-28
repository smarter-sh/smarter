"""
Validate the settings of an LLMClient against the capabilities of its model.

:func:`llmclient_settings_errors` is called by the validator of the LLMClient manifest's spec. It reports combinations
of defaultModel, defaultReasoningEffort, defaultTemperature and tools that can't work, with a message that recommends an
alternative. Settings that apply to only some of the LLMClient's requests are valid: the chat provider adapts the other
requests, and reports this in the sandbox mode of Smarter Chat.
"""

from typing import Optional

from smarter.lib.openai.enum import OPENAI_REASONING_EFFORTS

from .capabilities import (
    DEFAULT_TEMPERATURE,
    REASONING_EFFORT_NONE,
    OpenAIModelCapabilities,
)
from .table import (
    OPENAI_MODEL_CAPABILITIES,
    TOOLS_MODEL_SUGGESTION,
    TOOLS_WITH_REASONING_MODEL_SUGGESTION,
)


def closest_reasoning_effort(reasoning_effort: str, supported: tuple[str, ...]) -> str:
    """
    Return the supported reasoning effort that is closest to the requested one.

    :param reasoning_effort: The requested reasoning effort, e.g. 'minimal'.
    :param supported: The supported reasoning efforts, at least one.
    :returns: The closest effort, or the higher of two that are equally close. For example, 'low' for 'minimal' if
        'none' and 'low' are supported.
    """
    efforts = list(OPENAI_REASONING_EFFORTS)
    wanted = 0
    if reasoning_effort in efforts:
        wanted = efforts.index(reasoning_effort)
    closest = supported[0]
    closest_distance = None
    closest_position = -1
    for candidate in supported:
        position = 0
        if candidate in efforts:
            position = efforts.index(candidate)
        distance = abs(position - wanted)
        is_closer = closest_distance is None or distance < closest_distance
        is_higher_tie = distance == closest_distance and position > closest_position
        if is_closer or is_higher_tie:
            closest = candidate
            closest_distance = distance
            closest_position = position
    return closest


def reasoning_effort_error(model: str, reasoning_effort: str, capabilities: OpenAIModelCapabilities) -> Optional[str]:
    """
    Return an error message if the model doesn't support the defaultReasoningEffort.

    :param model: The defaultModel.
    :param reasoning_effort: The defaultReasoningEffort.
    :param capabilities: The capabilities of the model.
    :returns: The error message, or None.
    """
    if not capabilities.reasons:
        message = (
            f"defaultModel {model} doesn't reason, so it doesn't accept defaultReasoningEffort: {reasoning_effort}. "
            f"Remove defaultReasoningEffort, or choose a reasoning model, e.g. defaultModel: "
            f"{TOOLS_WITH_REASONING_MODEL_SUGGESTION}."
        )
        return message
    if reasoning_effort in capabilities.reasoning_efforts:
        return None
    listed = ", ".join(capabilities.reasoning_efforts)
    suggestion = closest_reasoning_effort(reasoning_effort, capabilities.reasoning_efforts)
    message = (
        f"defaultModel {model} doesn't support defaultReasoningEffort: {reasoning_effort}. It supports {listed}: "
        f"e.g. set defaultReasoningEffort: {suggestion}."
    )
    return message


def tools_error(model: str, capabilities: OpenAIModelCapabilities) -> Optional[str]:
    """
    Return an error message if the model doesn't support function tools.

    :param model: The defaultModel.
    :param capabilities: The capabilities of the model.
    :returns: The error message, or None.
    """
    if capabilities.accepts_tools:
        return None
    message = (
        f"defaultModel {model} can't use function tools in the chat completions api, so it can't use this "
        f"LLMClient's plugins, mcpClients or extensions. Choose a model that can, e.g. defaultModel: "
        f"{TOOLS_MODEL_SUGGESTION}, or remove them."
    )
    return message


def temperature_error(
    model: str,
    temperature: float,
    reasoning_effort: Optional[str],
    has_tools: bool,
    capabilities: OpenAIModelCapabilities,
) -> Optional[str]:
    """
    Return an error message if none of the LLMClient's requests can use the defaultTemperature.

    For example, a model may support the temperature only with a reasoning_effort of 'none'. If requests with tools use
    that effort, the setting is valid.

    :param model: The defaultModel.
    :param temperature: The defaultTemperature.
    :param reasoning_effort: The defaultReasoningEffort, or None.
    :param has_tools: Whether the LLMClient has tools.
    :param capabilities: The capabilities of the model.
    :returns: The error message, or None.
    """
    if capabilities.temperature == "rejected":
        message = f"defaultModel {model} doesn't accept a temperature. Remove defaultTemperature."
        return message
    if capabilities.accepts_temperature(temperature, reasoning_effort):
        return None
    supports_none = REASONING_EFFORT_NONE in capabilities.reasoning_efforts
    none_accepts_it = supports_none and capabilities.accepts_temperature(temperature, REASONING_EFFORT_NONE)
    tools_use_none = has_tools and capabilities.tools == "effort_none_only" and capabilities.accepts_tools
    if tools_use_none and none_accepts_it:
        return None
    if reasoning_effort is not None and reasoning_effort != REASONING_EFFORT_NONE:
        message = (
            f"defaultModel {model} accepts only its default temperature while it reasons, so defaultTemperature: "
            f"{temperature} doesn't work with defaultReasoningEffort: {reasoning_effort}. Remove defaultTemperature, "
            f"or set defaultTemperature: {DEFAULT_TEMPERATURE}"
        )
        if none_accepts_it:
            message = message + f", or set defaultReasoningEffort: {REASONING_EFFORT_NONE} to use this temperature."
        else:
            message = message + "."
        return message
    message = (
        f"defaultModel {model} accepts only its default temperature, so it would ignore defaultTemperature: "
        f"{temperature}. Remove defaultTemperature, or set defaultTemperature: {DEFAULT_TEMPERATURE}"
    )
    if none_accepts_it:
        message = message + f", or set defaultReasoningEffort: {REASONING_EFFORT_NONE} to use this temperature."
    else:
        message = message + "."
    return message


def llmclient_settings_errors(
    model: Optional[str],
    temperature: Optional[float],
    reasoning_effort: Optional[str],
    has_tools: bool,
) -> list[str]:
    """
    Return the errors in an LLMClient's settings with respect to the capabilities of its model.

    Only models in :data:`OPENAI_MODEL_CAPABILITIES` are validated.

    :param model: The defaultModel.
    :param temperature: The defaultTemperature, or None if it isn't set.
    :param reasoning_effort: The defaultReasoningEffort, or None if it isn't set.
    :param has_tools: Whether the LLMClient has plugins, mcpClients or extensions.
    :returns: The error messages.
    """
    errors: list[str] = []
    if model is None:
        return errors
    capabilities = OPENAI_MODEL_CAPABILITIES.get(model)
    if capabilities is None:
        return errors

    effective_effort = reasoning_effort
    if reasoning_effort is not None:
        error = reasoning_effort_error(model, reasoning_effort, capabilities)
        if error is not None:
            errors.append(error)
            effective_effort = None
    if has_tools:
        error = tools_error(model, capabilities)
        if error is not None:
            errors.append(error)
    if temperature is not None:
        error = temperature_error(model, temperature, effective_effort, has_tools, capabilities)
        if error is not None:
            errors.append(error)
    return errors


__all__ = [
    "closest_reasoning_effort",
    "llmclient_settings_errors",
    "reasoning_effort_error",
    "temperature_error",
    "tools_error",
]
