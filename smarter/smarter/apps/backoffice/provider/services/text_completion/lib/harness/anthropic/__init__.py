"""
The api of Anthropic's v1/messages, for the Providers whose ``api`` is ``anthropic-messages`` (ADR-045).

:class:`~.api.AnthropicMessagesApi` translates Smarter's requests, which are in OpenAI's Chat Completions format,
into Anthropic's Messages api, and its answers back.
"""

from .api import AnthropicMessagesApi

__all__ = ["AnthropicMessagesApi"]
