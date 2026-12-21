"""
The settings of an LLMClient that its model can never honor, each with the settings to use instead.

An LLMClient's manifest sets defaultModel, and may set defaultTemperature and defaultReasoningEffort, and give it
tools (plugins, mcpClients or extensions). Some combinations can never work: a reasoning_effort that the model
doesn't support, tools on a model that rejects them, or a temperature that the model refuses at every effort that
the LLMClient's requests use. :func:`llmclient_settings_errors` finds them when the manifest is applied, through
the LLMClient spec's validator, so that the person who wrote it learns at once, with a message that names the
setting to change and a value that works, rather than from a chat that fails later.

It checks the settings in the order in which they depend on each other: the reasoning effort first
(:func:`reasoning_effort_error`), then the tools (:func:`tools_error`), then the temperature
(:func:`temperature_error`), at the effort that the requests will really use. A temperature that only some of the
LLMClient's requests can use is not an error: e.g. a model that accepts it only with reasoning_effort 'none' uses
it in the requests that offer tools. The chat provider changes the other requests, and warns about them in Smarter
Chat's sandbox mode.

Only the models in :data:`~.table.OPENAI_MODEL_CAPABILITIES` are checked. Any other model, e.g. another provider's,
has no errors here, and :mod:`smarter.lib.openai.model_quirks` learns its rules from its errors at runtime.

:func:`closest_reasoning_effort` picks the effort that a message suggests: the supported one nearest to what was
asked, the higher on a tie, so that 'minimal' on a model that supports 'none' and 'low' suggests 'low'.
"""

from typing import Optional

from smarter.lib.openai.enum import OPENAI_REASONING_EFFORTS
from smarter.lib.openai.model_capabilities.capabilities import (
    DEFAULT_TEMPERATURE,
    REASONING_EFFORT_NONE,
    OpenAIModelCapabilities,
)
from smarter.lib.openai.model_capabilities.table import (
    OPENAI_MODEL_CAPABILITIES,
    TOOLS_MODEL_SUGGESTION,
    TOOLS_WITH_REASONING_MODEL_SUGGESTION,
)


def closest_reasoning_effort(reasoning_effort: str, supported: tuple[str, ...]) -> str:
    """
    The supported reasoning effort that is closest to the one asked for, the higher one on a tie.

    :param reasoning_effort: The reasoning effort asked for, e.g. 'minimal'.
    :param supported: The model's supported reasoning efforts, at least one.
    :returns: e.g. 'low' for 'minimal', when the model supports 'none' and 'low'.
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
    """The error for a defaultReasoningEffort that the model doesn't support, or None."""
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
    """The error for tools on a model that can't use them, or None."""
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
    The error for a defaultTemperature that the model can never use, or None.

    A temperature that some of the LLMClient's requests can use is not an error, e.g. on a model
    that accepts it only with reasoning_effort 'none', which the requests that offer tools use.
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
    The settings of an LLMClient that its model can never honor, each with the settings to use instead.

    Only the models in :data:`OPENAI_MODEL_CAPABILITIES` are checked: any other model, or none, has
    no errors. Settings that only some of the LLMClient's requests can use are not errors: the chat
    provider changes those requests, and warns about them in Smarter Chat's sandbox mode.

    :param model: The LLMClient's defaultModel.
    :param temperature: Its defaultTemperature, or None to leave it to the platform.
    :param reasoning_effort: Its defaultReasoningEffort, or None to leave it to the model.
    :param has_tools: Whether it has plugins, mcpClients or extensions.
    :returns: The errors, empty if there are none.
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
