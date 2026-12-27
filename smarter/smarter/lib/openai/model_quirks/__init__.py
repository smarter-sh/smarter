"""
Adapt chat completions requests to the parameters that each model supports.

OpenAI's models support different request parameters. For example, reasoning models reject temperatures that other
models accept. :func:`apply_model_quirks` adjusts a request before it is sent. The rules come from
:mod:`smarter.lib.openai.model_capabilities`, and are extended at runtime: when a model rejects a parameter, the caller
records it, and the process doesn't send that parameter to the model again.

The rules are shared by the chat providers
(:mod:`smarter.apps.backoffice.provider.services.text_completion.apis.openai`) and the LLM judge of the Guardrails
(:mod:`smarter.apps.backoffice.guardrail.services.strategies.clients`). The package must not import any app, because the
chat providers import the Guardrails.

- :mod:`.known_models`: the models that reject each parameter.
- :mod:`.const`: the names of the request parameters, and the error messages of the api.
- :mod:`.errors`: functions that determine from an error response which parameter was rejected.
- :mod:`.rules`: :func:`apply_model_quirks`.

To replace one of the sets of models in a test, patch it in :mod:`.known_models` and in each module that imports it by
name.
"""

from smarter.lib.openai.model_capabilities import (
    TOOLS_MODEL_SUGGESTION,
    TOOLS_WITH_REASONING_MODEL_SUGGESTION,
)

from .const import (
    PARALLEL_TOOL_CALLS_KEY,
    REASONING_EFFORT_KEY,
    REASONING_EFFORT_NONE,
    TEMPERATURE_KEY,
    TOOL_CHOICE_KEY,
    TOOL_KEYS,
    TOOLS_KEY,
)
from .errors import (
    error_message,
    rejected_parameter,
    rejects_tools_at_reasoning_effort,
    supported_reasoning_efforts,
)
from .known_models import (
    DEFAULT_TEMPERATURE_ONLY_MODELS,
    REASONING_MODEL_DEFAULT_TEMPERATURE,
    SUPPORTED_REASONING_EFFORTS,
    TEMPERATURE_REJECTED_MODELS,
    TOOLS_REJECT_REASONING_EFFORT_MODELS,
    TOOLS_REQUIRE_NO_REASONING_MODELS,
    TOOLS_UNSUPPORTED_MODELS,
    models_where,
)
from .rules import apply_model_quirks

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
