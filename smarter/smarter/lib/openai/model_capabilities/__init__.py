"""
What each of OpenAI's chat models accepts in v1/chat/completions, and the LLMClient settings that it can't honor.

OpenAI's models disagree about request parameters that look harmless: some accept only their
default temperature, some reject reasoning_effort altogether, some accept function tools only with
reasoning_effort 'none', some don't support 'none', and some reject tools or temperature at any
value. :data:`OPENAI_MODEL_CAPABILITIES` records the rules of every model in
``VALID_CHAT_COMPLETION_MODELS``, as a live survey of the api found them on 2026-11-08.

Smarter uses the table in three places:

- :func:`llmclient_settings_errors` rejects an LLMClient manifest whose settings its model can never
  honor, when it is applied, with the settings to use instead.
- :mod:`smarter.lib.openai.model_quirks` starts its model sets from it, and changes each request
  to what its model accepts. It still learns at runtime, from the vendor's errors, for a model that
  is not here, or whose rules changed.
- The vendor tests check it: ``smarter/apps/backoffice/provider/tests/test_vendor_quirks.py`` against a
  simulator of the vendor, and ``test_vendor_quirks_live.py``, tagged ``vendor``, against the real api.

When a model is added to ``VALID_CHAT_COMPLETION_MODELS``, add it here: a test fails until it is.
Run the vendor tests to find its rules.

The package's modules:

- :mod:`.capabilities`: :class:`OpenAIModelCapabilities`, the rules that describe one model.
- :mod:`.table`: :data:`OPENAI_MODEL_CAPABILITIES`, every model's rules, and the models that messages suggest.
- :mod:`.settings_errors`: :func:`llmclient_settings_errors`, the checks of an LLMClient's settings.

This package imports nothing of the apps, so that the manifest models and the chat providers can
both import it.
"""

from smarter.lib.openai.model_capabilities.capabilities import (
    DEFAULT_TEMPERATURE,
    REASONING_EFFORT_NONE,
    OpenAIModelCapabilities,
    TemperatureRule,
    ToolsRule,
)
from smarter.lib.openai.model_capabilities.settings_errors import (
    closest_reasoning_effort,
    llmclient_settings_errors,
    reasoning_effort_error,
    temperature_error,
    tools_error,
)
from smarter.lib.openai.model_capabilities.table import (
    OPENAI_MODEL_CAPABILITIES,
    TOOLS_MODEL_SUGGESTION,
    TOOLS_WITH_REASONING_MODEL_SUGGESTION,
)

__all__ = [
    "DEFAULT_TEMPERATURE",
    "OPENAI_MODEL_CAPABILITIES",
    "REASONING_EFFORT_NONE",
    "OpenAIModelCapabilities",
    "TOOLS_MODEL_SUGGESTION",
    "TOOLS_WITH_REASONING_MODEL_SUGGESTION",
    "TemperatureRule",
    "ToolsRule",
    "closest_reasoning_effort",
    "llmclient_settings_errors",
    "reasoning_effort_error",
    "temperature_error",
    "tools_error",
]
