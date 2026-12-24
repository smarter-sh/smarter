"""
Memory: facts that a visitor tells an LLMClient, which it remembers in their later chat sessions.

An LLMClient whose manifest turns on ``spec.config.memory`` offers its LLM two tools: one that saves a fact that the
person told it, e.g. that they prefer metric units, and one that deletes a fact. The LLM reads the visitor's facts in the
system message of each of their prompts. Memory is built on the visitors of profiles
(:mod:`smarter.apps.backoffice.visitor.visitors`), and shares everything that protects them:

- **Consent.** A visitor exists only once the page that embeds the chat says that the person agreed (``profileConsent``),
  and belongs to one LLMClient.
- **Forgetting.** "Forget me" deletes the visitor, and their facts with them.
- **Retention.** A visitor, and their facts, are deleted ``spec.config.profile.retentionDays`` after their last visit, 90
  days for an LLMClient without a profile.

The modules:

- :mod:`~smarter.apps.backoffice.visitor.memories.context`: the facts of the visitor whom a prompt answers, loaded once.
- :mod:`~smarter.apps.backoffice.visitor.memories.summary`: the facts, as the system message lists them.
- :mod:`~smarter.apps.backoffice.visitor.memories.toolkit`: the LLM's memory tools, and why the one that saves a fact is
  withdrawn once a tool's result enters the prompt.
- :mod:`~smarter.apps.backoffice.visitor.memories.storage`: saving and deleting facts, which the worker does.

A fact is personal data, and is never logged. The call that saved it stays, as every tool call does, with the fact in
its arguments: in the session's :class:`~smarter.apps.backoffice.prompt.models.PromptToolCall` rows, and in the
journal's record of the prompt.
"""

from .context import (
    Memory,
    VisitorMemories,
    current_visitor_memories,
    load_visitor_memories,
    visitor_memories_context,
)
from .summary import memories_summary
from .toolkit import FORGET, REMEMBER, MemoryToolkit

__all__ = [
    "FORGET",
    "REMEMBER",
    "Memory",
    "MemoryToolkit",
    "VisitorMemories",
    "current_visitor_memories",
    "load_visitor_memories",
    "memories_summary",
    "visitor_memories_context",
]
