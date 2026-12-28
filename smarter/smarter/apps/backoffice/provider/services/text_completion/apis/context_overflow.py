"""
Recognize a provider's rejection of a request that is longer than its model's context window.

Every provider rejects such a request, but each says so in words of its own, and the servers that imitate OpenAI's
api (vLLM, Ollama, LM Studio, Together AI, Fireworks, ...) each copy a different vendor's words. So both apis,
:mod:`~smarter.apps.backoffice.provider.services.text_completion.apis.openai` and
:mod:`~smarter.apps.backoffice.provider.services.text_completion.apis.anthropic`, ask
:func:`context_overflow_of` about their errors, and the harness reads the answer from the
:class:`~.base.ProviderRejection`: the request was too long, and, when the provider said so, how many tokens the
model's context window holds. The harness then compacts the conversation and sends the request again
(:mod:`~smarter.apps.backoffice.harness.base.compaction`), and remembers the
window, so that the next request is compacted before it is sent.
"""

import re
from dataclasses import dataclass
from http import HTTPStatus
from typing import Optional

CONTEXT_OVERFLOW_CODES = frozenset({"context_length_exceeded"})
"""The error codes with which a provider says that a request is too long: OpenAI's, which its imitators copy."""

CONTEXT_OVERFLOW_STATUSES = frozenset({HTTPStatus.BAD_REQUEST.value, HTTPStatus.REQUEST_ENTITY_TOO_LARGE.value})
"""The statuses of a rejection for length: 400, or 413 from some servers.

A 429 that says a request is "too large" is about a rate limit of tokens per minute, never the context window.
"""

CONTEXT_WINDOW_PATTERNS = (
    # OpenAI, and the servers that copy its message (vLLM, LM Studio, Together AI, Fireworks, ...):
    #   "This model's maximum context length is 128000 tokens. However, your messages resulted in 131072 tokens."
    re.compile(r"maximum context length is (?P<limit>[\d,]+)"),
    # Anthropic, when the input alone is too long:
    #   "prompt is too long: 214523 tokens > 200000 maximum"
    re.compile(r"prompt is too long: [\d,]+ tokens > (?P<limit>[\d,]+)"),
    # Anthropic, when the input and max_tokens together are too long:
    #   "input length and `max_tokens` exceed context limit: 188240 + 21333 > 200000"
    re.compile(r"exceed context limit: [\d,]+ \+ [\d,]+ > (?P<limit>[\d,]+)"),
    # Google's Gemini api, through its OpenAI-compatible endpoint:
    #   "The input token count (1210000) exceeds the maximum number of tokens allowed (1048576)."
    re.compile(r"input token count \([\d,]+\) exceeds the maximum number of tokens allowed \((?P<limit>[\d,]+)\)"),
    # Mistral, and servers that report the window on its own: "... exceeds the model's context length of 32768"
    re.compile(r"context (?:length|window|size) (?:of|is) (?P<limit>[\d,]+)"),
)
"""
Patterns of the messages with which providers say that a request is longer than the model's context window.

Each is matched against the message in lower case. Its group ``limit`` is the window that the message names, e.g.
``200,000`` from Anthropic's.
"""

CONTEXT_OVERFLOW_PHRASES = (
    "context_length_exceeded",
    "context length exceeded",
    "exceeds the context window",
    "exceeds the model's context",
    "exceeds context window",
    "exceed context limit",
    "maximum context length",
    "prompt is too long",
    "input is too long",
    "too many input tokens",
    "reduce the length of the messages",
)
"""Phrases that say that a request is longer than the model's context, without the window's size."""


@dataclass(frozen=True)
class ContextOverflow:
    """
    A provider's rejection of a request that is longer than its model's context window.

    :param context_window: The model's context window, in tokens, when the provider's message says it, or None.
    """

    context_window: Optional[int] = None


def window_in(message: str) -> Optional[int]:
    """
    Return the context window that a provider's message names, if any.

    :param message: The message, lower-cased.
    :returns: The window, in tokens, or None when no pattern of :data:`CONTEXT_WINDOW_PATTERNS` finds one.
    """
    for pattern in CONTEXT_WINDOW_PATTERNS:
        match = pattern.search(message)
        if match is None:
            continue
        # the number may be written with thousands separators, e.g. "200,000".
        digits = match.group("limit").replace(",", "")
        window = int(digits)
        if window > 0:
            return window
    return None


def context_overflow_of(status_code: int, message: str, code: Optional[str] = None) -> Optional[ContextOverflow]:
    """
    Return whether a provider's error says that the request is longer than the model's context window.

    :param status_code: The error's HTTP status.
    :param message: The provider's message.
    :param code: The provider's error code, e.g. OpenAI's ``context_length_exceeded``, if it has one.
    :returns: The overflow, with the window when the message names it, or None for any other error.
    """
    if status_code not in CONTEXT_OVERFLOW_STATUSES:
        return None
    lowered = message.lower()
    window = window_in(lowered)
    if code in CONTEXT_OVERFLOW_CODES:
        return ContextOverflow(context_window=window)
    if window is not None:
        return ContextOverflow(context_window=window)
    for phrase in CONTEXT_OVERFLOW_PHRASES:
        if phrase in lowered:
            return ContextOverflow()
    return None


__all__ = ["CONTEXT_OVERFLOW_CODES", "ContextOverflow", "context_overflow_of", "window_in"]
