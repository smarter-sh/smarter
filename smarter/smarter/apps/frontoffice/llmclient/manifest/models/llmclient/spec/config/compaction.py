"""
Smarter API Manifest - LLMClient.spec.config.compaction.

How a long conversation is kept within what the LLM may read. Every request sends the whole conversation again, so
each prompt of a long chat costs more than the one before, and a long enough chat no longer fits in the model's
context window. Before a request passes ``threshold`` of its budget, Smarter compacts the conversation, as a coding
agent compacts its session: it first clears the results of old tool calls, which are usually the largest messages and
the least needed later; if that isn't enough, it has the LLM summarize the older turns, and sends the summary in their
place, with the latest ``keepRecentTurns`` turns word for word. The summary keeps the person's goals, the facts and
numbers they gave, what was decided and what is still open, and the next summary builds on it, so a chat can go on
for as long as the person wants. A request that the model rejects as too long anyway is compacted and sent again.

The conversation's history is never changed: the chat, the journal and the workbench keep every message, and the
compaction is a note in the history, which the prompt engineer sees in sandbox mode. Each summary is charged to the
LLMClient, as a ``compaction`` charge, so its budgets apply to it. See
:mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction`.

Without the block, compaction is on, with the defaults below and the platform's
``SMARTER_LLM_MAX_CONTEXT_TOKENS``.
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

MINIMUM_CONTEXT_TOKENS = 2_000
"""The smallest budget of tokens that a manifest may give a request: a system prompt, a summary and one turn."""

MAXIMUM_CONTEXT_TOKENS = 10_000_000
"""The largest budget of tokens that a manifest may give a request, beyond any model's window today."""

DEFAULT_THRESHOLD = 0.8
"""The share of the budget at which a conversation is compacted, unless the manifest says otherwise."""

MINIMUM_THRESHOLD = 0.5
"""The smallest share of the budget at which a manifest may compact a conversation."""

MAXIMUM_THRESHOLD = 0.95
"""The largest share of the budget at which a manifest may compact a conversation.

Above it, a long answer, or one more large tool result, would pass the budget before the next compaction.
"""

DEFAULT_KEEP_RECENT_TURNS = 2
"""How many of the latest turns a compaction keeps word for word, unless the manifest says otherwise."""

MAXIMUM_KEEP_RECENT_TURNS = 20
"""The most of the latest turns that a manifest may keep word for word."""

MAXIMUM_INSTRUCTIONS_LENGTH = 2_000
"""The longest instructions that a manifest may add to the summary's."""

MAXIMUM_MODEL_NAME_LENGTH = 255
"""The longest name of the model that writes the summaries."""


class SAMLLMClientSpecConfigCompaction(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.compaction.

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
            f"{class_identifier}.enabled[bool]. Optional. Compacts a long conversation before it passes the budget: "
            "the results of old tool calls are cleared, then the older turns are summarized. False cuts the oldest "
            "turns instead, without a summary. True by default. Example: false."
        ),
    )
    maxContextTokens: Optional[int] = Field(
        default=None,
        ge=MINIMUM_CONTEXT_TOKENS,
        le=MAXIMUM_CONTEXT_TOKENS,
        description=(
            f"{class_identifier}.maxContextTokens[int]. Optional. The most tokens of the conversation that one "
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
            f"{class_identifier}.threshold[float]. Optional. The share of maxContextTokens at which the conversation "
            f"is compacted. {DEFAULT_THRESHOLD} by default, from {MINIMUM_THRESHOLD} to {MAXIMUM_THRESHOLD}. "
            "Example: 0.75."
        ),
    )
    keepRecentTurns: int = Field(
        default=DEFAULT_KEEP_RECENT_TURNS,
        ge=1,
        le=MAXIMUM_KEEP_RECENT_TURNS,
        description=(
            f"{class_identifier}.keepRecentTurns[int]. Optional. How many of the latest turns (a person's message, "
            "and everything that answers it) a compaction keeps word for word, with their tool results. Fewer are "
            f"kept when they alone pass the budget. {DEFAULT_KEEP_RECENT_TURNS} by default, at most "
            f"{MAXIMUM_KEEP_RECENT_TURNS}. Example: 3."
        ),
    )
    clearToolResults: bool = Field(
        default=True,
        description=(
            f"{class_identifier}.clearToolResults[bool]. Optional. Clears the results of old tool calls before "
            "anything is summarized: the LLM reads that the result was cleared, and may call the tool again. False "
            "keeps them until their turns are summarized. True by default. Example: false."
        ),
    )
    model: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAXIMUM_MODEL_NAME_LENGTH,
        description=(
            f"{class_identifier}.model[str]. Optional. The model that writes the summaries, one of the LLMClient's "
            "Provider's models, e.g. a smaller and cheaper one. The LLMClient's own model by default. Example: "
            "'gpt-5-mini'."
        ),
    )
    instructions: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=MAXIMUM_INSTRUCTIONS_LENGTH,
        description=(
            f"{class_identifier}.instructions[str]. Optional. What the summaries must keep, in addition to what "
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
