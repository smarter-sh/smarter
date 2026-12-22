"""
The capabilities of every OpenAI chat model that Smarter offers: :data:`OPENAI_MODEL_CAPABILITIES`.

Each model in ``VALID_CHAT_COMPLETION_MODELS`` has an entry here, as a live survey of the api found it on
2026-11-08, and a test fails until a new model is added. Models of one family behave alike, so the table names a
handful of profiles, e.g. :data:`LEGACY` for gpt-4o and gpt-4.1 (no reasoning, and everything else goes) or
:data:`NEEDS_NONE` for gpt-5.6 and gpt-6 (tools and a temperature only with reasoning_effort 'none'), and maps
each dated and undated model name to its profile. A model whose rules change gets a new profile, rather than an
edit to one that other models share.

The table is read in three places: by :func:`~.settings_errors.llmclient_settings_errors`, which refuses an
LLMClient whose settings its model can never honor; by :mod:`smarter.lib.openai.model_quirks`, whose model sets
start from it; and by the vendor tests, ``smarter/apps/backoffice/provider/tests/test_vendor_quirks.py`` against a simulator
of the vendor built from the table, and ``test_vendor_quirks_live.py``, tagged ``vendor``, against the real api,
which fails when a model no longer behaves as the table says.

:data:`TOOLS_MODEL_SUGGESTION` and :data:`TOOLS_WITH_REASONING_MODEL_SUGGESTION` are the models that error messages
suggest in place of one that can't do what an LLMClient asks of it. They are here, beside the table, so that a
suggestion is always a model that the table says can do it.
"""

from smarter.lib.openai.model_capabilities.capabilities import OpenAIModelCapabilities

TOOLS_MODEL_SUGGESTION = "gpt-6-luna"
"""A model that can use function tools in /v1/chat/completions, which messages suggest in place of one that can't."""

TOOLS_WITH_REASONING_MODEL_SUGGESTION = "gpt-5.2"
"""A reasoning model that uses function tools in /v1/chat/completions at any reasoning effort, which messages suggest."""

ALL_EFFORTS = ("none", "low", "medium", "high", "xhigh")
NO_NONE_EFFORTS = ("low", "medium", "high", "xhigh")


LEGACY = OpenAIModelCapabilities(reasoning_efforts=(), max_tokens=True, temperature="any", tools="any")
"""Gpt-4o and gpt-4.1: no reasoning, everything else goes."""

CHAT_LATEST = OpenAIModelCapabilities(
    reasoning_efforts=("medium",), max_tokens=False, temperature="default_only", tools="any"
)
"""Chat-latest: reasoning at medium only, and its default temperature only."""

SEARCH = OpenAIModelCapabilities(reasoning_efforts=(), max_tokens=True, temperature="rejected", tools="rejected")
"""Gpt-5-search-api: no temperature, no tools, no reasoning_effort."""

GPT_5_2 = OpenAIModelCapabilities(
    reasoning_efforts=ALL_EFFORTS, max_tokens=False, temperature="default_only_with_effort", tools="any"
)
"""Gpt-5.2: tools at any effort, and a temperature unless it reasons at an explicit effort."""

GPT_5_4 = OpenAIModelCapabilities(
    reasoning_efforts=ALL_EFFORTS,
    max_tokens=False,
    temperature="default_only_with_effort",
    tools="no_explicit_effort",
)
"""Gpt-5.4: tools at the default effort or 'none'."""

GPT_5_5 = OpenAIModelCapabilities(
    reasoning_efforts=ALL_EFFORTS,
    max_tokens=False,
    temperature="default_only_unless_none",
    tools="no_explicit_effort",
)
"""Gpt-5.5: tools at the default effort or 'none', and a temperature only with 'none'."""

NEEDS_NONE = OpenAIModelCapabilities(
    reasoning_efforts=ALL_EFFORTS,
    max_tokens=False,
    temperature="default_only_unless_none",
    tools="effort_none_only",
)
"""Gpt-5.6 and gpt-6: tools and a temperature only with reasoning_effort 'none'."""

NO_NONE = OpenAIModelCapabilities(
    reasoning_efforts=NO_NONE_EFFORTS,
    max_tokens=False,
    temperature="default_only_unless_none",
    tools="effort_none_only",
)
"""Gpt-6-astra and gpt-6.1-sol: tools only with 'none', which they don't support, so never, and the default temperature only."""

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
"""The capabilities of every model in ``VALID_CHAT_COMPLETION_MODELS``."""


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
