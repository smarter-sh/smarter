"""
The models that are known to reject a request parameter: the sets that every caller of the api shares.

Each set holds the models that break one rule, e.g. :data:`TOOLS_REQUIRE_NO_REASONING_MODELS`, the models that accept
function tools only with reasoning_effort 'none'. A set starts with what the capability table,
:data:`~smarter.lib.openai.model_capabilities.OPENAI_MODEL_CAPABILITIES`, says (:func:`models_where`), and grows at
runtime: when a model rejects a request, the caller that sent it adds the model to the set that its error names,
and :func:`~.rules.apply_model_quirks` changes every later request to that model, from any caller in the process.
The chat providers and the Guardrails' LLM judge therefore pay for a failed request at most once per model and
process, whichever of them sent it, for a model that is not in the table, or whose rules changed.

:data:`SUPPORTED_REASONING_EFFORTS` maps each model to the reasoning_effort values that it accepts, an empty tuple for
one that rejects the parameter, and is learned the same way, from the vendor's list of supported values.

The sets are module attributes that callers mutate, never replace, so that every module that imported one by name
sees what another learned. :mod:`~smarter.lib.openai.model_quirks.rules` reads them through this module at each call, so a test replaces a set here,
with ``patch.object(known_models, "<SET>", ...)``, and in each module that imported it by name.
"""

from typing import Callable

from smarter.lib.openai.model_capabilities import (
    DEFAULT_TEMPERATURE,
    OPENAI_MODEL_CAPABILITIES,
    OpenAIModelCapabilities,
)


def models_where(rule: Callable[[OpenAIModelCapabilities], bool]) -> set[str]:
    """
    The models of :data:`~smarter.lib.openai.model_capabilities.OPENAI_MODEL_CAPABILITIES` whose capabilities match a rule.

    :param rule: A function of a model's capabilities, that returns whether the model belongs.
    :returns: The models' names.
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
Models whose v1/chat/completions endpoint rejects function tools unless reasoning_effort is 'none'.

OpenAI returns a 400 for these models when a request has tools and omits reasoning_effort, because
their default effort is not 'none'. A model that fails this way at runtime is added to the set, so
each process pays for the failed request at most once per model. reasoning_effort is never sent
otherwise, unless the LLMClient sets it, because older models such as gpt-4o-mini, and some
OpenAI-compatible providers, reject the parameter.
"""

TOOLS_REJECT_REASONING_EFFORT_MODELS: set[str] = models_where(
    lambda capabilities: capabilities.tools == "no_explicit_effort"
)
"""
Models whose v1/chat/completions endpoint accepts function tools at their default reasoning effort, but not at another one.

OpenAI rejects a request with tools to these models when it sets reasoning_effort to anything but
'none', e.g. an LLMClient's defaultReasoningEffort 'high'. Such requests set reasoning_effort to
'none'. A request that omits reasoning_effort is sent as is. A model that fails this way at runtime
is added to the set.
"""

SUPPORTED_REASONING_EFFORTS: dict[str, tuple[str, ...]] = {
    model: capabilities.reasoning_efforts for model, capabilities in OPENAI_MODEL_CAPABILITIES.items()
}
"""
The reasoning_effort values that each model supports.

An empty tuple: the model rejects the parameter.

A request with a reasoning_effort that its model doesn't support is sent without it, so the model
reasons at its default effort. A model that is not here is learned at runtime, from the vendor's
error: "Supported values are: 'low', 'medium', 'high', and 'xhigh'", or, for a model that doesn't
reason, "Unrecognized request argument supplied: reasoning_effort".
"""

TOOLS_UNSUPPORTED_MODELS: set[str] = models_where(lambda capabilities: not capabilities.accepts_tools)
"""
Models whose v1/chat/completions endpoint rejects function tools at every reasoning effort.

OpenAI accepts function tools for the reasoning models among these only in /v1/responses. In
/v1/chat/completions it rejects a request with tools unless reasoning_effort is 'none', and these
models don't support 'none' (e.g. "Supported values are: 'low', 'medium', 'high', and 'xhigh'").
The search models reject tools altogether, with a 404. Requests with tools to these models are sent
without their tools, so the LLM still answers, without them. A model that rejects tools this way
at runtime is added to the set, so each process pays for the failed requests at most once per model.
"""

DEFAULT_TEMPERATURE_ONLY_MODELS: set[str] = models_where(
    lambda capabilities: capabilities.temperature in ("default_only", "default_only_unless_none", "rejected")
)
"""
Models that reject any temperature but their default when reasoning_effort is not sent.

OpenAI returns a 400 for these models, e.g. "'temperature' does not support 0.2 with this model.
Only the default (1) value is supported." Their reasoning runs at its default effort when a request
omits reasoning_effort, such as the final answer after tool calls, and reasoning models accept only
the default temperature. A model that fails this way at runtime is added to the set, and later
requests to it that omit reasoning_effort omit temperature too, so each process pays for the failed
request at most once per model. The search models reject any temperature, the default too, so they
are here as well.
"""

TEMPERATURE_REJECTED_MODELS: set[str] = models_where(lambda capabilities: capabilities.temperature == "rejected")
"""
Models that reject every temperature, their default too, e.g. the search models.

They are also in :data:`DEFAULT_TEMPERATURE_ONLY_MODELS`, so requests to them omit temperature. For
the others in that set, a defaultTemperature equal to the model's default is what the model used,
so a warning about it would be a false positive (#993). For these, it is not.
"""

REASONING_MODEL_DEFAULT_TEMPERATURE = DEFAULT_TEMPERATURE
"""The only temperature that OpenAI's reasoning models accept while they reason, which warnings suggest."""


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
