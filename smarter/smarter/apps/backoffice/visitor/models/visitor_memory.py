"""
The VisitorMemory model: one fact that a visitor told an LLMClient, which it remembers in their later chat sessions.

The LLM saves a fact with its ``smarter_memory_remember`` tool, as it sums up what the visitor said, e.g. "Prefers
metric units.", and deletes one with ``smarter_memory_forget``. Only the person's own messages can lead to a fact: the
tool is withdrawn as soon as a tool's result enters the prompt
(:mod:`smarter.apps.backoffice.visitor.memories.toolkit`). The worker writes and deletes the rows
(:mod:`smarter.apps.backoffice.visitor.tasks.memories`), and keeps at most the LLMClient's ``maxMemories`` of them for
each visitor, the newest.

A fact is personal data. It is never logged, and is deleted with its visitor: when they ask to be forgotten, or
``retentionDays`` after their last visit. The call that saved it stays, as every tool call does: in the session's
:class:`~smarter.apps.backoffice.prompt.models.PromptToolCall` rows, and in the journal's record of the prompt.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .visitor import Visitor

MAXIMUM_MEMORY_LENGTH = 300
"""The most characters of one fact."""


class VisitorMemory(TimestampedModel):
    """
    A fact that a visitor told an LLMClient, which the LLM reads in each of their prompts.

    See :mod:`smarter.apps.backoffice.visitor.memories`.
    """

    # pylint: disable=C0115
    class Meta:
        indexes = [
            models.Index(fields=["visitor", "-created_at"], name="visitor_memory_newest_idx"),
        ]

    visitor = models.ForeignKey(Visitor, on_delete=models.CASCADE, related_name="memories")

    #: The fact, e.g. "Prefers metric units."
    text = models.CharField(max_length=MAXIMUM_MEMORY_LENGTH)

    #: The chat session in which the visitor told it, or null once that session is deleted.
    prompt = models.ForeignKey(
        "prompt.Prompt", on_delete=models.SET_NULL, null=True, blank=True, related_name="visitor_memories"
    )

    def __str__(self) -> str:
        """
        Return the ids of the visitor and the fact, but never the fact, which is personal data.

        :returns: The visitor's id and the fact's own, e.g. ``42 - 913``.
        """
        return f"{self.visitor_id} - {self.pk}"  # type: ignore[attr-defined]


__all__ = ["MAXIMUM_MEMORY_LENGTH", "VisitorMemory"]
