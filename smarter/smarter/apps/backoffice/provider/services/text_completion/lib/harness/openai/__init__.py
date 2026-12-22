"""
The harness that runs prompts against OpenAI-compatible text completion APIs.

:class:`OpenAICompatibleHarness` runs a prompt from start to finish: see its
:meth:`~OpenAICompatibleHarness.harness`. It is built from one mixin per concern, each in its own
module:

- :mod:`.request_response`: prepares each request, and charges, records and formats the responses.
- :mod:`.toolkits`: offers the LLM the tools of the LLMClient's plugins, MCP servers, extensions and
  Vectorsearches.
- :mod:`.tool_calls`: answers the LLM's tool calls, and charges and records each one.
- :mod:`.caching`: answers the first message of a conversation from the cache.
- :mod:`.guardrails`: runs the LLMClient's input and output guardrails.
- :mod:`.completions`: sends each request, changed to what its model accepts.
- :mod:`.model_warnings`: warns, in sandbox mode, about the LLMClient's settings that its model
  doesn't accept.
- :mod:`.interview`: holds the LLMClient's Interview with each person, one step per prompt.

:mod:`.messages` removes Smarter's own messages and fields from a conversation before it is sent,
and :mod:`.const` holds the constants.
"""

from .client import OpenAICompatibleHarness
from .const import (
    BLOCKED_MESSAGE_PLACEHOLDER,
    MARKDOWN_SYSTEM_PROMPT,
    MAX_HISTORY_CHARACTERS,
    MAX_REQUEST_ATTEMPTS,
    OPENAI_TOOL_CHOICE,
)
from .messages import add_markdown_system_prompt, provider_messages

__all__ = [
    "BLOCKED_MESSAGE_PLACEHOLDER",
    "MARKDOWN_SYSTEM_PROMPT",
    "MAX_HISTORY_CHARACTERS",
    "MAX_REQUEST_ATTEMPTS",
    "OPENAI_TOOL_CHOICE",
    "OpenAICompatibleHarness",
    "add_markdown_system_prompt",
    "provider_messages",
]
