"""
The facts that the LLMClient remembers about the visitor whom a prompt is answering, loaded once per prompt.

The LLMClient api view loads them with :func:`load_visitor_memories`, once, before the prompt runs, and holds them for
the prompt in a context variable with :func:`visitor_memories_context`, as it holds the visitor's profile
(:mod:`smarter.apps.backoffice.visitor.personalization.context`). The harness reads them with
:func:`current_visitor_memories`: it adds them to the system message, and offers the LLM the memory tools.

A prompt has no memories, and no memory tools, when its session names no visitor, when the person withdrew their consent,
or when the LLMClient's owner turned memory off. A visitor who agreed, and hasn't told the LLMClient anything yet, has
memories with no facts: the tools are offered, so that the LLM can save the first.
"""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Optional

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.visitor.models import VisitorMemory
from smarter.apps.frontoffice.llmclient.models import LLMClient


@dataclass(frozen=True)
class Memory:
    """
    One fact that a visitor told the LLMClient.

    :ivar id: The fact's id, with which the LLM deletes it.
    :ivar text: The fact, e.g. "Prefers metric units."
    """

    id: int
    text: str = field(repr=False)


@dataclass(frozen=True)
class VisitorMemories:
    """
    What the LLMClient remembers about one visitor, as a prompt reads it.

    :ivar visitor_id: The visitor's id.
    :ivar prompt_id: The id of the chat session that the prompt belongs to, which a new fact names.
    :ivar max_memories: The most facts that the LLMClient keeps for a visitor: its ``spec.config.memory.maxMemories``.
    :ivar memories: The facts, oldest first.
    """

    visitor_id: int
    prompt_id: Optional[int]
    max_memories: int
    memories: tuple[Memory, ...] = field(default_factory=tuple)

    def ids(self) -> set[int]:
        """
        Return the ids of the visitor's facts.

        :returns: The ids.
        """
        ids = {memory.id for memory in self.memories}
        return ids


_visitor_memories: ContextVar[Optional[VisitorMemories]] = ContextVar("smarter_visitor_memories", default=None)
"""The memories of the visitor whom this thread's prompt is answering, set by :func:`visitor_memories_context`."""


@contextlib.contextmanager
def visitor_memories_context(memories: Optional[VisitorMemories]) -> Generator[None]:
    """
    Hold a visitor's memories for the prompt that runs inside the ``with`` block.

    :param memories: The memories, or None for a prompt that remembers nobody.
    :yields: Nothing.
    """
    token = _visitor_memories.set(memories)
    try:
        yield
    finally:
        _visitor_memories.reset(token)


def current_visitor_memories() -> Optional[VisitorMemories]:
    """
    Return the memories of the visitor whom the current prompt is answering.

    :returns: The memories, or None outside a prompt, or for a prompt that remembers nobody.
    """
    return _visitor_memories.get()


def load_visitor_memories(prompt: Optional[Prompt]) -> Optional[VisitorMemories]:
    """
    Load the facts that the LLMClient remembers about the visitor whom a chat session names, for its next prompt.

    :param prompt: The chat session.
    :returns: The memories, which may have no facts, or None if the session names no visitor, or the LLMClient
        remembers nothing.
    """
    if prompt is None:
        return None
    visitor_id: Optional[int] = prompt.visitor_id  # type: ignore[attr-defined]
    if visitor_id is None:
        return None
    llmclient: LLMClient = prompt.llmclient
    settings = llmclient.memory_settings()
    if settings is None or not settings.enabled:
        return None
    newest = VisitorMemory.objects.filter(visitor_id=visitor_id).order_by("-created_at", "-pk")
    rows = list(newest.values_list("pk", "text")[: settings.maxMemories])
    memories: list[Memory] = []
    # newest first from the database, oldest first for the LLM, which reads them as a history.
    for memory_id, text in reversed(rows):
        memories.append(Memory(id=memory_id, text=text))
    loaded = VisitorMemories(
        visitor_id=visitor_id,
        prompt_id=prompt.pk,
        max_memories=settings.maxMemories,
        memories=tuple(memories),
    )
    return loaded


__all__ = [
    "Memory",
    "VisitorMemories",
    "current_visitor_memories",
    "load_visitor_memories",
    "visitor_memories_context",
]
