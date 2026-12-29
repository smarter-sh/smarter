"""
The ``spec.config.compaction`` section of an LLMClient manifest.

It specifies how a long conversation is kept within the model's context window. Every request contains the entire
conversation, so each prompt costs more than the one before, until the conversation no longer fits. When a request would
exceed ``threshold`` of its token budget, Smarter compacts the conversation in two steps:

1. The results of old tool calls are cleared, because they are usually the largest messages and the least needed later.
2. If that is not sufficient, the LLM summarizes the older turns. The summary replaces them in the request, and the
   latest ``keepRecentTurns`` turns are sent verbatim.

The summary retains the person's goals, the facts and numbers that they gave, the decisions, and the open questions. The
next summary builds on it, so the length of a chat is not limited. A request that the model nevertheless rejects as too
long is compacted and sent again.

The history of the conversation is not changed: the chat, the journal and the workbench retain every message. The
compaction is recorded in the history, where prompt engineers see it in sandbox mode. Each summary is billed to the
LLMClient as a ``compaction`` charge, to which its budgets apply. See
:mod:`smarter.apps.backoffice.harness.base.compaction`.

Without the section, compaction is on, with the defaults below and the platform's ``SMARTER_LLM_MAX_CONTEXT_TOKENS``.
"""

import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"
"""The name of this section in the models' error messages."""

MINIMUM_CONTEXT_TOKENS = 2_000
"""The smallest value of ``maxContextTokens``, which leaves room for a system prompt, a summary and one turn."""

MAXIMUM_CONTEXT_TOKENS = 10_000_000
"""The largest value of ``maxContextTokens``, which exceeds the context window of any current model."""

DEFAULT_THRESHOLD = 0.8
"""The default share of the token budget at which a conversation is compacted."""

MINIMUM_THRESHOLD = 0.5
"""The smallest value of ``threshold``."""

MAXIMUM_THRESHOLD = 0.95
"""
The largest value of ``threshold``.

With a higher one, a long answer or another large tool result could exceed the budget before the next compaction.
"""

DEFAULT_KEEP_RECENT_TURNS = 2
"""The default number of recent turns that a compaction keeps verbatim."""

MAXIMUM_KEEP_RECENT_TURNS = 20
"""The largest value of ``keepRecentTurns``."""

MAXIMUM_INSTRUCTIONS_LENGTH = 2_000
"""The maximum length of ``instructions``, in characters."""

MAXIMUM_MODEL_NAME_LENGTH = 255
"""The maximum length of the name of the model that writes the summaries, in characters."""


class SAMLLMClientSpecConfigCompaction(AbstractSAMSpecBase):
    """
    When the earlier turns of a long conversation are summarized, and by which model.

    Example::

        compaction:
          maxContextTokens: 64000
          threshold: 0.8
          keepRecentTurns: 2
          model: gpt-5-mini
          instructions: Keep every course code and price that the student asked about.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    enabled: bool = Field(
        default=True,
        description=(
            "Compacts a long conversation before it passes the budget: "
            "the results of old tool calls are cleared, then the older turns are summarized. False cuts the oldest "
            "turns instead, without a summary. True by default. Example: false."
        ),
    )
    maxContextTokens: Optional[int] = Field(
        default=None,
        ge=MINIMUM_CONTEXT_TOKENS,
        le=MAXIMUM_CONTEXT_TOKENS,
        description=(
            "The most tokens of the conversation that one "
            "request sends the LLM. More keeps more of a long chat word for word, and costs more per prompt. The "
            "model's context window, less its answer's tokens, is the most that it can be. The platform's "
            f"SMARTER_LLM_MAX_CONTEXT_TOKENS by default. At least {MINIMUM_CONTEXT_TOKENS}. Example: 64000."
        ),
    )
    threshold: float = Field(
        default=DEFAULT_THRESHOLD,
        ge=MINIMUM_THRESHOLD,
        le=MAXIMUM_THRESHOLD,
        description=(
            "The share of maxContextTokens at which the conversation "
            f"is compacted. {DEFAULT_THRESHOLD} by default, from {MINIMUM_THRESHOLD} to {MAXIMUM_THRESHOLD}. "
            "Example: 0.75."
        ),
    )
    keepRecentTurns: int = Field(
        default=DEFAULT_KEEP_RECENT_TURNS,
        ge=1,
        le=MAXIMUM_KEEP_RECENT_TURNS,
        description=(
            "How many of the latest turns (a person's message, "
            "and everything that answers it) a compaction keeps word for word, with their tool results. Fewer are "
            f"kept when they alone pass the budget. {DEFAULT_KEEP_RECENT_TURNS} by default, at most "
            f"{MAXIMUM_KEEP_RECENT_TURNS}. Example: 3."
        ),
    )
    clearToolResults: bool = Field(
        default=True,
        description=(
            "Clears the results of old tool calls before "
            "anything is summarized: the LLM reads that the result was cleared, and may call the tool again. False "
            "keeps them until their turns are summarized. True by default. Example: false."
        ),
    )
    model: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAXIMUM_MODEL_NAME_LENGTH,
        description=(
            "The model that writes the summaries, one of the LLMClient's "
            "Provider's models, e.g. a smaller and cheaper one. The LLMClient's own model by default. Example: "
            "'gpt-5-mini'."
        ),
    )
    instructions: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAXIMUM_INSTRUCTIONS_LENGTH,
        description=(
            "What the summaries must keep, in addition to what "
            "every summary keeps: the person's goals, the facts and numbers they gave, the decisions, and what is "
            "still open. Example: 'Keep every course code and price that the student asked about.'"
        ),
    )


__all__ = [
    "DEFAULT_KEEP_RECENT_TURNS",
    "DEFAULT_THRESHOLD",
    "MAXIMUM_CONTEXT_TOKENS",
    "MINIMUM_CONTEXT_TOKENS",
    "SAMLLMClientSpecConfigCompaction",
]
