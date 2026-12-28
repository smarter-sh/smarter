"""
The capabilities of OpenAI's chat models.

Models with the same capabilities share a profile, such as :data:`LEGACY`. If the capabilities of a single model change,
assign it another profile instead of modifying the shared one.

The entries were determined by a survey of the api on 2026-11-08, and are verified by the live vendor tests.
"""

from .capabilities import OpenAIModelCapabilities

TOOLS_MODEL_SUGGESTION = "gpt-6-luna"
"""A model with support for function tools, which error messages recommend."""

TOOLS_WITH_REASONING_MODEL_SUGGESTION = "gpt-5.2"
"""A model with support for function tools at every reasoning effort, which error messages recommend."""

ALL_EFFORTS = ("none", "low", "medium", "high", "xhigh")
"""Every reasoning effort, for models that can also respond without reasoning."""

NO_NONE_EFFORTS = ("low", "medium", "high", "xhigh")
"""The reasoning efforts of models that always reason."""


LEGACY = OpenAIModelCapabilities(reasoning_efforts=(), max_tokens=True, temperature="any", tools="any")
"""The capabilities of gpt-4o and gpt-4.1: any temperature and tools, but no reasoning."""

CHAT_LATEST = OpenAIModelCapabilities(
    reasoning_efforts=("medium",), max_tokens=False, temperature="default_only", tools="any"
)
"""The capabilities of chat-latest: tools, medium reasoning effort, and only the default temperature."""

SEARCH = OpenAIModelCapabilities(reasoning_efforts=(), max_tokens=True, temperature="rejected", tools="rejected")
"""The capabilities of gpt-5-search-api: no reasoning, temperature or tools."""

GPT_5_2 = OpenAIModelCapabilities(
    reasoning_efforts=ALL_EFFORTS, max_tokens=False, temperature="default_only_with_effort", tools="any"
)
"""
The capabilities of gpt-5.2: tools at every reasoning effort.

Only the default temperature is supported with an explicit reasoning_effort other than 'none'.
"""

GPT_5_4 = OpenAIModelCapabilities(
    reasoning_efforts=ALL_EFFORTS,
    max_tokens=False,
    temperature="default_only_with_effort",
    tools="no_explicit_effort",
)
"""
The capabilities of gpt-5.4: tools only at the default reasoning effort or 'none'.

Only the default temperature is supported with an explicit reasoning_effort other than 'none'.
"""

GPT_5_5 = OpenAIModelCapabilities(
    reasoning_efforts=ALL_EFFORTS,
    max_tokens=False,
    temperature="default_only_unless_none",
    tools="no_explicit_effort",
)
"""
The capabilities of gpt-5.5: tools only at the default reasoning effort or 'none'.

Temperatures other than the default are supported only with a reasoning_effort of 'none'.
"""

NEEDS_NONE = OpenAIModelCapabilities(
    reasoning_efforts=ALL_EFFORTS,
    max_tokens=False,
    temperature="default_only_unless_none",
    tools="effort_none_only",
)
"""
The capabilities of gpt-5.6 and gpt-6: tools only with a reasoning_effort of 'none'.

Temperatures other than the default are also supported only with that effort.
"""

NO_NONE = OpenAIModelCapabilities(
    reasoning_efforts=NO_NONE_EFFORTS,
    max_tokens=False,
    temperature="default_only_unless_none",
    tools="effort_none_only",
)
"""
The capabilities of gpt-6-astra and gpt-6.1-sol: neither tools nor temperatures other than the default.

Both would require a reasoning_effort of 'none', which these models don't support.
"""

OPENAI_MODEL_CAPABILITIES: dict[str, OpenAIModelCapabilities] = {
    "chat-latest": CHAT_LATEST,
    "gpt-4.1": LEGACY,
    "gpt-4.1-2025-04-14": LEGACY,
    "gpt-4.1-mini": LEGACY,
    "gpt-4.1-mini-2025-04-14": LEGACY,
    "gpt-4o": LEGACY,
    "gpt-4o-2024-08-06": LEGACY,
    "gpt-4o-2024-11-20": LEGACY,
    "gpt-4o-mini": LEGACY,
    "gpt-4o-mini-2024-07-18": LEGACY,
    "gpt-5-search-api": SEARCH,
    "gpt-5-search-api-2025-10-14": SEARCH,
    "gpt-5.2": GPT_5_2,
    "gpt-5.2-2025-12-11": GPT_5_2,
    "gpt-5.4": GPT_5_4,
    "gpt-5.4-2026-03-05": GPT_5_4,
    "gpt-5.4-mini": GPT_5_4,
    "gpt-5.4-mini-2026-03-17": GPT_5_4,
    "gpt-5.5": GPT_5_5,
    "gpt-5.5-2026-04-23": GPT_5_5,
    "gpt-5.6-luna": NEEDS_NONE,
    "gpt-5.6-sol": NEEDS_NONE,
    "gpt-5.6-terra": NEEDS_NONE,
    "gpt-6-astra": NO_NONE,
    "gpt-6-luna": NEEDS_NONE,
    "gpt-6-sol": NEEDS_NONE,
    "gpt-6.1-sol": NO_NONE,
}
"""The capabilities of each model in ``VALID_CHAT_COMPLETION_MODELS``."""


__all__ = [
    "ALL_EFFORTS",
    "CHAT_LATEST",
    "GPT_5_2",
    "GPT_5_4",
    "GPT_5_5",
    "LEGACY",
    "NEEDS_NONE",
    "NO_NONE",
    "NO_NONE_EFFORTS",
    "OPENAI_MODEL_CAPABILITIES",
    "SEARCH",
    "TOOLS_MODEL_SUGGESTION",
    "TOOLS_WITH_REASONING_MODEL_SUGGESTION",
]
