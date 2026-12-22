"""
What OpenAI's models accept, learned at runtime and shared by every caller of the chat completions api.

Reasoning models reject some parameters that older models accept. The chat providers
(:mod:`smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness`) and the
Guardrails' LLM judge (:mod:`smarter.apps.backoffice.guardrail.services.strategies.clients`) both call the api,
and both learn which models these are: a model that rejects a request is added to a set here, so that
each process pays for the failed request at most once per model, whichever caller made it. The sets
start with what :mod:`smarter.lib.openai.model_capabilities` knows about each model.

The package's modules:

- :mod:`.known_models`: the sets of models that reject each parameter, which every caller shares and grows.
- :mod:`.const`: the request keys that the rules change, and the vendor's messages.
- :mod:`.errors`: what a vendor's error says was rejected.
- :mod:`.rules`: :func:`apply_model_quirks`, which changes a request before it is sent.

A test that replaces one of the sets patches :mod:`.known_models`, where :func:`apply_model_quirks` reads it, and
each module that imported the set by name.

This package imports nothing of the apps, so that both can import it: the chat providers import the
Guardrails, which may not import the chat providers in turn.
"""

from smarter.lib.openai.model_capabilities import (
    TOOLS_MODEL_SUGGESTION,
    TOOLS_WITH_REASONING_MODEL_SUGGESTION,
)
from smarter.lib.openai.model_quirks.const import (
    PARALLEL_TOOL_CALLS_KEY,
    REASONING_EFFORT_KEY,
    REASONING_EFFORT_NONE,
    TEMPERATURE_KEY,
    TOOL_CHOICE_KEY,
    TOOL_KEYS,
    TOOLS_KEY,
)
from smarter.lib.openai.model_quirks.errors import (
    error_message,
    rejected_parameter,
    rejects_tools_at_reasoning_effort,
    supported_reasoning_efforts,
)
from smarter.lib.openai.model_quirks.known_models import (
    DEFAULT_TEMPERATURE_ONLY_MODELS,
    REASONING_MODEL_DEFAULT_TEMPERATURE,
    SUPPORTED_REASONING_EFFORTS,
    TEMPERATURE_REJECTED_MODELS,
    TOOLS_REJECT_REASONING_EFFORT_MODELS,
    TOOLS_REQUIRE_NO_REASONING_MODELS,
    TOOLS_UNSUPPORTED_MODELS,
    models_where,
)
from smarter.lib.openai.model_quirks.rules import apply_model_quirks

__all__ = [
    "DEFAULT_TEMPERATURE_ONLY_MODELS",
    "PARALLEL_TOOL_CALLS_KEY",
    "REASONING_EFFORT_KEY",
    "REASONING_EFFORT_NONE",
    "REASONING_MODEL_DEFAULT_TEMPERATURE",
    "SUPPORTED_REASONING_EFFORTS",
    "TEMPERATURE_KEY",
    "TEMPERATURE_REJECTED_MODELS",
    "TOOLS_KEY",
    "TOOLS_MODEL_SUGGESTION",
    "TOOLS_REJECT_REASONING_EFFORT_MODELS",
    "TOOLS_REQUIRE_NO_REASONING_MODELS",
    "TOOLS_UNSUPPORTED_MODELS",
    "TOOLS_WITH_REASONING_MODEL_SUGGESTION",
    "TOOL_CHOICE_KEY",
    "TOOL_KEYS",
    "apply_model_quirks",
    "error_message",
    "models_where",
    "rejected_parameter",
    "rejects_tools_at_reasoning_effort",
    "supported_reasoning_efforts",
]
