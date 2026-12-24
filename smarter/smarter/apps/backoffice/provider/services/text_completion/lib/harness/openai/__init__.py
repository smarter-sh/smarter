"""
The api of OpenAI's v1/chat/completions, which most LLM providers offer.

Smarter's conversations are already in this api's format (ADR-045), so :class:`~.api.OpenAIChatCompletionsApi` sends a
request as it is, with the ``openai`` package, and describes the package's errors for the harness.
"""

from .api import OpenAIChatCompletionsApi

__all__ = ["OpenAIChatCompletionsApi"]
