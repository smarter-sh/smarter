"""
The request parameters that each of OpenAI's chat models supports in v1/chat/completions.

:data:`OPENAI_MODEL_CAPABILITIES` describes every model in ``VALID_CHAT_COMPLETION_MODELS``. It is used in three places:

- :func:`llmclient_settings_errors` validates the settings of an LLMClient manifest.
- :mod:`smarter.lib.openai.model_quirks` adapts each request to its model.
- The vendor tests compare it with a simulator (``smarter/apps/backoffice/provider/tests/test_vendor_quirks.py``) and
  with the api itself (``test_vendor_quirks_live.py``, tagged ``vendor``).

When you add a model to ``VALID_CHAT_COMPLETION_MODELS``, run the vendor tests to determine its capabilities, and add
them here. A unit test fails for a model without an entry.

- :mod:`.capabilities`: :class:`OpenAIModelCapabilities`, the capabilities of one model.
- :mod:`.table`: :data:`OPENAI_MODEL_CAPABILITIES`, and the models that error messages recommend.
- :mod:`.settings_errors`: :func:`llmclient_settings_errors`.

The package must not import any app, because both the manifest models and the chat providers import it.
"""

from .capabilities import (
    DEFAULT_TEMPERATURE,
    REASONING_EFFORT_NONE,
    OpenAIModelCapabilities,
    TemperatureRule,
    ToolsRule,
)
from .settings_errors import (
    closest_reasoning_effort,
    llmclient_settings_errors,
    reasoning_effort_error,
    temperature_error,
    tools_error,
)
from .table import (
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
