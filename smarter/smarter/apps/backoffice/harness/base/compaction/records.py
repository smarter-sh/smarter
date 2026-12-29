"""
The record of a compaction: what the requests send in place of a long conversation's older messages.

A compaction never changes the conversation's history. It appends a note, which says in words what Smarter did, and
which carries a :class:`CompactionRecord` in its ``smarter_compaction`` field. Each request reads the newest record
and sends the conversation as it says
(:mod:`~smarter.apps.backoffice.harness.base.compaction.view`): the system prompt,
the summary of the older turns, then the messages that the record keeps, with the results of old tool calls cleared or
shortened. Each record is complete on its own: a later compaction's summary builds on the earlier one, and its lists of
tool results include the earlier ones, so only the newest record counts.

The record says where the messages that it keeps begin by counting back from its own note, rather than by their
place in the thread, so that a request that adds a message of its own before the thread, e.g. a system prompt, reads
it the same way.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

COMPACTION_RECORD_VERSION = 1
"""The version of :class:`CompactionRecord` that this module writes."""

CompactionTrigger = Literal["threshold", "overflow"]
"""Why a conversation was compacted.

- ``threshold``: a request was about to pass the share of its budget that the LLMClient's ``threshold`` sets.
- ``overflow``: the model rejected a request as longer than its context window.
"""


class CompactionUsage(BaseModel):
    """
    The tokens of the request that wrote a compaction's summary.

    The LLM writes the summary, so it costs tokens like any other request, and they are charged to the LLMClient.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_tokens: int = Field(..., ge=0, description="The tokens of the summary's request.")
    completion_tokens: int = Field(..., ge=0, description="The tokens of the summary.")
    total_tokens: int = Field(..., ge=0, description="All of them.")


class CompactionRecord(BaseModel):
    """
    What the requests send in place of a long conversation's older messages, as one compaction decided.

    **Example:**

    .. code-block:: json

        {
            "version": 1,
            "trigger": "threshold",
            "kept_messages": 14,
            "summary": "## The person's goals\\n- Enrol in an evening Python course ...",
            "summarized_messages": 38,
            "cleared_tool_call_ids": ["call_8xa1", "call_8xa2"],
            "trimmed_tool_call_ids": ["call_9qe4"],
            "trim_characters": 6000,
            "tokens_before": 27410,
            "tokens_after": 9120,
            "context_limit": 32000,
            "model": "gpt-5-mini",
            "usage": {"prompt_tokens": 18250, "completion_tokens": 690, "total_tokens": 18940}
        }
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = Field(default=COMPACTION_RECORD_VERSION, description="The record's version.")
    trigger: CompactionTrigger = Field(..., description="Why the conversation was compacted.")
    kept_messages: int = Field(
        ...,
        ge=0,
        description=(
            "How many of the messages just before the record's note the requests still send, word for word. Every "
            "message after the note is sent too. The system messages before them are always sent."
        ),
    )
    summary: Optional[str] = Field(
        default=None,
        description="The summary of every earlier message, which the requests send in their place; None for none.",
    )
    summarized_messages: int = Field(
        default=0, ge=0, description="How many of the LLM's and the person's messages the summary covers in all."
    )
    cleared_tool_call_ids: list[str] = Field(
        default_factory=list,
        description="The tool calls whose results the requests replace with a line that says that they were cleared.",
    )
    trimmed_tool_call_ids: list[str] = Field(
        default_factory=list,
        description="The tool calls whose results the requests send shortened to their beginning and their end.",
    )
    trim_characters: int = Field(
        default=0, ge=0, description="How many characters of each shortened result the requests send."
    )
    tokens_before: int = Field(..., ge=0, description="The estimated tokens of the request before the compaction.")
    tokens_after: int = Field(..., ge=0, description="The estimated tokens of the request after it.")
    context_limit: int = Field(..., ge=0, description="The most tokens that the request could send.")
    model: Optional[str] = Field(default=None, description="The model that wrote the summary, if one was written.")
    usage: Optional[CompactionUsage] = Field(
        default=None, description="The tokens of the summary's request, if one was written."
    )


__all__ = [
    "COMPACTION_RECORD_VERSION",
    "CompactionRecord",
    "CompactionTrigger",
    "CompactionUsage",
]
