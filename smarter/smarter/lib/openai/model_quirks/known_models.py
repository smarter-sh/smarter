"""
The models that are known to reject specific request parameters.

Each set contains the models to which one rule of :func:`~.rules.apply_model_quirks` applies. The sets are initialized
from :data:`~smarter.lib.openai.model_capabilities.OPENAI_MODEL_CAPABILITIES`. When a model that isn't listed there
rejects a parameter, the caller adds it to the corresponding set, so each process sends at most one such request per
model. Similarly, :data:`SUPPORTED_REASONING_EFFORTS` maps each model to the values of reasoning_effort that it
supports.

Modify the sets in place and never reassign them, because other modules import them by name.
"""

from typing import Callable

from smarter.lib.openai.model_capabilities import (
    DEFAULT_TEMPERATURE,
    OPENAI_MODEL_CAPABILITIES,
    OpenAIModelCapabilities,
)


def models_where(rule: Callable[[OpenAIModelCapabilities], bool]) -> set[str]:
    """
    Return the models whose capabilities satisfy a condition.

    :param rule: A predicate of a model's capabilities.
    :returns: The names of the models in :data:`~smarter.lib.openai.model_capabilities.OPENAI_MODEL_CAPABILITIES` for
        which it returns True.
    """
    models = set()
    for model, capabilities in OPENAI_MODEL_CAPABILITIES.items():
        if rule(capabilities):
            models.add(model)
    return models


# The sets below start with what the capability table says, and grow at runtime, from the vendor's
# errors, with models that are not in the table, or whose rules changed.

TOOLS_REQUIRE_NO_REASONING_MODELS: set[str] = models_where(
    lambda capabilities: capabilities.tools == "effort_none_only" and capabilities.accepts_tools
)
"""
Models that support function tools in v1/chat/completions only with a reasoning_effort of 'none'.

Their default effort isn't 'none', so the api returns 400 for a request that has tools and omits reasoning_effort. The
parameter isn't added to the requests of other models, because some of them, such as gpt-4o-mini, reject it.
"""

TOOLS_REJECT_REASONING_EFFORT_MODELS: set[str] = models_where(
    lambda capabilities: capabilities.tools == "no_explicit_effort"
)
"""
Models that support function tools in v1/chat/completions only at their default reasoning effort or 'none'.

If a request with tools specifies another reasoning_effort, e.g. because an LLMClient's defaultReasoningEffort is
'high', it is changed to 'none'. A request without reasoning_effort is sent unchanged.
"""

SUPPORTED_REASONING_EFFORTS: dict[str, tuple[str, ...]] = {
    model: capabilities.reasoning_efforts for model, capabilities in OPENAI_MODEL_CAPABILITIES.items()
}
"""
The values of reasoning_effort that each model supports, or an empty tuple if the model rejects the parameter.

An unsupported reasoning_effort is removed from the request, so that the model uses its default. For models that aren't
listed, the values are determined from the api's error message.
"""

TOOLS_UNSUPPORTED_MODELS: set[str] = models_where(lambda capabilities: not capabilities.accepts_tools)
"""
Models that don't support function tools in v1/chat/completions.

These are the reasoning models that support tools only with a reasoning_effort of 'none' but don't support that value,
for which OpenAI offers tools only in /v1/responses, and the search models. Tools are removed from requests to these
models, so the LLM responds without them.
"""

DEFAULT_TEMPERATURE_ONLY_MODELS: set[str] = models_where(
    lambda capabilities: capabilities.temperature in ("default_only", "default_only_unless_none", "rejected")
)
"""
Models that reject any temperature other than their default if the request omits reasoning_effort.

Reasoning models support only their default temperature while they reason, and without reasoning_effort, they reason at
their default effort. The temperature is removed from such requests. The set includes the models in
:data:`TEMPERATURE_REJECTED_MODELS`.
"""

TEMPERATURE_REJECTED_MODELS: set[str] = models_where(lambda capabilities: capabilities.temperature == "rejected")
"""
Models that reject the temperature parameter regardless of its value, e.g. the search models.

For these models, a defaultTemperature always causes a warning. For the other models in
:data:`DEFAULT_TEMPERATURE_ONLY_MODELS`, a value equal to the model's default has no effect and causes no warning.
"""

REASONING_MODEL_DEFAULT_TEMPERATURE = DEFAULT_TEMPERATURE
"""The only temperature that OpenAI's reasoning models support while they reason."""


__all__ = [
    "DEFAULT_TEMPERATURE_ONLY_MODELS",
    "REASONING_MODEL_DEFAULT_TEMPERATURE",
    "SUPPORTED_REASONING_EFFORTS",
    "TEMPERATURE_REJECTED_MODELS",
    "TOOLS_REJECT_REASONING_EFFORT_MODELS",
    "TOOLS_REQUIRE_NO_REASONING_MODELS",
    "TOOLS_UNSUPPORTED_MODELS",
    "models_where",
]
