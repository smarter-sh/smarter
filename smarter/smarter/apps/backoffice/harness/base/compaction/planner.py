"""
Decide how to compact a conversation, before anything is sent: what to clear, what to shorten, what to summarize.

The plan is pure: it reads the thread, the newest compaction's record, and the request's budget, and returns what the
next record should say, and which messages the LLM must summarize, if any. :class:`~.mixin.CompactionMixin` carries
it out. Each step costs less of the conversation than the next, so each is taken only when the ones before it are
not enough:

1. **Nothing**, while the request's estimated tokens are within ``threshold`` of its limit.
2. **Clear old tool results.** The results of tool calls, e.g. a web page, a query's rows or a document, are usually
   the largest messages of a conversation, and the least needed once the LLM has answered from them. The results
   outside the latest ``keepRecentTurns`` turns are cleared, the oldest first, until the request is within
   :data:`TARGET_SHARE_OF_THRESHOLD` of its threshold. A result shorter than :data:`MINIMUM_CLEARED_CHARACTERS` is
   kept: clearing it saves little, and costs the LLM a call to fetch it again.
3. **Shorten an oversized recent result**, one that alone holds more than :data:`MAXIMUM_RESULT_SHARE` of the
   limit, to its beginning and its end.
4. **Summarize the older turns.** The turns before the latest ``keepRecentTurns`` are summarized, with the previous
   summary, and the requests send the summary in their place. Fewer turns are kept, down to one, when the kept
   turns alone would pass the target. A turn is a person's message and everything that answers it, so a tool call
   is never kept without its result, nor a result without its call, and a tool call that waits for the person or
   an approver is always in the latest turn, which is kept.

Aiming below the threshold, rather than at it, leaves room for the next turns, so that a long chat is compacted
every few turns rather than at every one.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from smarter.apps.backoffice.llmtool.attachments.view import older_images_as_notes
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
    tool_call_id_of,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text

from .budget import (
    RequestSize,
    characters_for_tokens,
    estimated_tokens,
    message_size,
)
from .records import CompactionRecord, CompactionTrigger
from .view import (
    SYSTEM_ROLES,
    cleared_result_text,
    kept_start,
    view_of,
)

LLM_ROLES = frozenset(OpenAIMessageKeys.all_openai_roles)
"""The roles of the messages that a request sends: the OpenAI protocol's.

Smarter's own notes are never sent.
"""

TARGET_SHARE_OF_THRESHOLD = 0.6
"""The share of the threshold that a compaction aims for, e.g. 48% of the limit with a threshold of 80%."""

MINIMUM_CLEARED_CHARACTERS = 500
"""The shortest tool result that a compaction clears."""

MAXIMUM_RESULT_SHARE = 0.25
"""The largest share of the limit that one recent tool result may hold before it is shortened."""

TRIMMED_RESULT_SHARE = 0.1
"""The share of the limit to which an oversized recent tool result is shortened."""

MINIMUM_SUMMARY_TOKENS = 1_024
"""The fewest tokens that a summary may hold."""

MAXIMUM_SUMMARY_TOKENS = 8_192
"""The most tokens that a summary may hold."""

SUMMARY_SHARE = 0.15
"""The share of the limit that a summary may hold, between :data:`MINIMUM_SUMMARY_TOKENS` and the maximum."""


@dataclass(frozen=True)
class CompactionSettings:
    """
    The settings of an LLMClient's compactions, from its manifest's ``spec.config.compaction``, or the defaults.

    The defaults here are the manifest's own, which a test compares.

    :param max_context_tokens: The LLMClient's budget of tokens for one request.
    :param enabled: Whether to compact; if not, the oldest turns are cut instead.
    :param threshold: The share of the limit at which a request is compacted.
    :param keep_recent_turns: How many of the latest turns a compaction keeps word for word.
    :param clear_tool_results: Whether old tool results are cleared before anything is summarized.
    :param model: The model that writes the summaries, or None for the LLMClient's own.
    :param instructions: What the summaries must keep, in addition to what every summary keeps, or None.
    """

    max_context_tokens: int
    enabled: bool = True
    threshold: float = 0.8
    keep_recent_turns: int = 2
    clear_tool_results: bool = True
    model: Optional[str] = None
    instructions: Optional[str] = None


@dataclass(frozen=True)
class CompactionPlan:
    """
    A compaction to carry out: the record of its note, and the messages that the LLM must summarize, if any.

    :param record: The record, whose ``summary`` is the previous one until the LLM writes the new one, and whose
        ``kept_messages`` counts back from the end of the thread as it was planned.
    :param kept_from: The place in the thread of the first message that the requests send word for word.
    :param summarize_from: The place of the first message to summarize.
    :param summarize_to: The place after the last message to summarize: :attr:`kept_from`, for a plan that
        summarizes.
    :param summary_tokens: The most tokens of the new summary.
    """

    record: CompactionRecord
    kept_from: int
    summarize_from: int = 0
    summarize_to: int = 0
    summary_tokens: int = 0

    @property
    def summarizes(self) -> bool:
        """Whether the LLM must summarize messages: there are some between :attr:`summarize_from` and the kept ones."""
        return self.summarize_to > self.summarize_from


def summary_token_budget(limit: int) -> int:
    """
    Return the most tokens that a summary may hold, for a request's limit.

    :param limit: The most tokens that a request may send.
    :returns: :data:`SUMMARY_SHARE` of it, between :data:`MINIMUM_SUMMARY_TOKENS` and :data:`MAXIMUM_SUMMARY_TOKENS`.
        A small limit lowers the minimum to a quarter of the limit, so that the summary leaves room for the turns that
        the request sends word for word.
    """
    tokens = int(limit * SUMMARY_SHARE)
    # limit // 4 is a quarter of the limit, rounded down.
    minimum = min(MINIMUM_SUMMARY_TOKENS, limit // 4)
    tokens = max(tokens, minimum)
    tokens = min(tokens, MAXIMUM_SUMMARY_TOKENS)
    return tokens


def llm_size(messages: Sequence[SmarterThreadMessage]) -> RequestSize:
    """
    Return the size of the messages that a request sends of some: those whose role is the OpenAI protocol's.

    :param messages: The messages, with Smarter's notes.
    :returns: Their size.
    """
    size = RequestSize()
    for message in older_images_as_notes(messages):
        if role_of(message) in LLM_ROLES:
            size = size + message_size(message)
    return size


def turn_starts(thread: Sequence[SmarterThreadMessage], start: int) -> list[int]:
    """
    Return where each turn begins, from a place in the thread on: at each of the person's messages.

    :param thread: The conversation's messages.
    :param start: The first place to look at.
    :returns: The places of the person's messages, oldest first.
    """
    starts: list[int] = []
    for index in range(start, len(thread)):
        if role_of(thread[index]) == OpenAIMessageKeys.USER_MESSAGE_KEY:
            starts.append(index)
    return starts


def recent_turns_start(starts: Sequence[int], keep: int, default: int) -> int:
    """
    Return where the latest turns begin.

    :param starts: The places where turns begin, oldest first.
    :param keep: How many of the latest turns.
    :param default: The place to return when there are no turns.
    :returns: The place of the first of the latest ``keep`` turns, or of the first turn when there are fewer.
    """
    if not starts:
        return default
    # starts[-keep] is the keep-th place from the end, e.g. starts[-2] is the second to last.
    index = max(len(starts) - keep, 0)
    return starts[index]


def tool_result_characters(message: SmarterThreadMessage) -> int:
    """
    Return the length of a tool message's result.

    :param message: The tool message.
    :returns: Its text's characters.
    """
    text = content_text(content_of(message))
    return len(text)


@dataclass
class _Draft:
    """
    A plan while it is being built.

    :ivar tokens: The estimated tokens of the request, which decrease with each step.
    :ivar cleared: The ids of the tool calls whose results are cleared.
    :ivar trimmed: The ids of the tool calls whose results are shortened.
    :ivar trim_characters: The most characters that are kept of a shortened result.
    """

    tokens: int
    cleared: list[str]
    trimmed: list[str]
    trim_characters: int


def clear_old_results(
    thread: Sequence[SmarterThreadMessage],
    start: int,
    end: int,
    draft: _Draft,
    target: int,
    ratio: float,
) -> None:
    """
    Clear the results of old tool calls, the oldest first, until the request is within its target.

    :param thread: The conversation's messages.
    :param start: The place of the first message that the requests send word for word.
    :param end: The place where the latest turns begin, whose results are kept.
    :param draft: The draft record, changed in place.
    :param target: The tokens to aim for.
    :param ratio: The characters of a token.
    """
    for index in range(start, end):
        if draft.tokens <= target:
            return
        message = thread[index]
        tool_call_id = tool_call_id_of(message)
        if tool_call_id is None or tool_call_id in draft.cleared or tool_call_id in draft.trimmed:
            continue
        characters = tool_result_characters(message)
        if characters < MINIMUM_CLEARED_CHARACTERS:
            continue
        # the stub's name doesn't change its length by much: "a tool" stands for any name here.
        saved_characters = characters - len(cleared_result_text("a tool", characters))
        draft.cleared.append(tool_call_id)
        draft.tokens -= int(saved_characters / ratio)


def trim_oversized_results(
    thread: Sequence[SmarterThreadMessage],
    start: int,
    draft: _Draft,
    limit: int,
    ratio: float,
) -> None:
    """
    Shorten each tool result that alone holds more than :data:`MAXIMUM_RESULT_SHARE` of the limit.

    :param thread: The conversation's messages.
    :param start: The place of the first message whose results may be shortened.
    :param draft: The draft record, changed in place.
    :param limit: The most tokens that a request may send.
    :param ratio: The characters of a token.
    """
    largest = characters_for_tokens(int(limit * MAXIMUM_RESULT_SHARE), ratio)
    trim_characters = characters_for_tokens(int(limit * TRIMMED_RESULT_SHARE), ratio)
    for index in range(start, len(thread)):
        message = thread[index]
        tool_call_id = tool_call_id_of(message)
        if tool_call_id is None or tool_call_id in draft.cleared or tool_call_id in draft.trimmed:
            continue
        characters = tool_result_characters(message)
        if characters <= largest:
            continue
        draft.trimmed.append(tool_call_id)
        draft.trim_characters = trim_characters
        draft.tokens -= int((characters - trim_characters) / ratio)


def ids_in(thread: Sequence[SmarterThreadMessage], start: int, tool_call_ids: Sequence[str]) -> list[str]:
    """
    Return the tool call ids whose results are in the thread from a place on, in their order.

    A record lists only the results that its requests still send, so it doesn't grow with a long conversation.

    :param thread: The conversation's messages.
    :param start: The first place.
    :param tool_call_ids: The ids.
    :returns: The ids that are answered from ``start`` on.
    """
    wanted = set(tool_call_ids)
    found: list[str] = []
    for message in thread[start:]:
        tool_call_id = tool_call_id_of(message)
        if tool_call_id is not None and tool_call_id in wanted:
            found.append(tool_call_id)
    return found


def summarized_count(thread: Sequence[SmarterThreadMessage], start: int, end: int) -> int:
    """
    Return how many of the LLM's and the person's messages lie between two places, which a summary covers.

    :param thread: The conversation's messages.
    :param start: The first place.
    :param end: The place after the last.
    :returns: The count, without system messages and Smarter's notes.
    """
    count = 0
    for message in thread[start:end]:
        role = role_of(message)
        if role in LLM_ROLES and role not in SYSTEM_ROLES:
            count += 1
    return count


def system_size(thread: Sequence[SmarterThreadMessage], end: int) -> RequestSize:
    """
    Return the size of the system messages before a place, which a compacted request always sends.

    :param thread: The conversation's messages.
    :param end: The place.
    :returns: Their size.
    """
    size = RequestSize()
    for message in thread[:end]:
        if role_of(message) in SYSTEM_ROLES:
            size = size + message_size(message)
    return size


def tail_tokens(
    thread: Sequence[SmarterThreadMessage], split: int, draft: _Draft, overhead: RequestSize, ratio: float
) -> int:
    """
    Return the tokens of a request that sends the system messages, the turns from a place on, and its overhead.

    The draft's cleared and shortened results count as they would be sent.

    :param thread: The conversation's messages.
    :param split: The place of the first kept turn.
    :param draft: The draft record.
    :param overhead: The size of what the request sends beyond the thread, e.g. its tools.
    :param ratio: The characters of a token.
    :returns: The tokens, without the summary's.
    """
    record = CompactionRecord(
        trigger="threshold",
        kept_messages=len(thread) - split,
        cleared_tool_call_ids=list(draft.cleared),
        trimmed_tool_call_ids=list(draft.trimmed),
        trim_characters=draft.trim_characters,
        tokens_before=0,
        tokens_after=0,
        context_limit=0,
    )
    view = view_of(thread, len(thread), record)
    size = llm_size(view) + overhead
    tokens = estimated_tokens(size, ratio)
    return tokens


def choose_split(
    thread: Sequence[SmarterThreadMessage],
    starts: Sequence[int],
    previous_start: int,
    settings: CompactionSettings,
    draft: _Draft,
    overhead: RequestSize,
    budget: tuple[int, int, float],
) -> Optional[int]:
    """
    Return where the kept turns begin after a summary: as many of the latest turns as fit, down to one.

    :param thread: The conversation's messages.
    :param starts: The places where turns begin, after the previous compaction's kept messages begin.
    :param previous_start: The place where the previous compaction's kept messages begin.
    :param settings: The compaction's settings.
    :param draft: The draft record.
    :param overhead: The size of what the request sends beyond the thread.
    :param budget: The target, the summary's tokens, and the characters of a token.
    :returns: The place, or None when nothing before the latest turn can be summarized, e.g. a conversation of one
        turn.
    """
    target, summary_tokens, ratio = budget
    candidates: list[int] = []
    # keep counts down from the settings' turns to 1: the first that fits keeps the most of the conversation.
    for keep in range(settings.keep_recent_turns, 0, -1):
        split = recent_turns_start(starts, keep, previous_start)
        # a split must leave something to summarize: a message of the person's or the LLM's before it.
        if summarized_count(thread, previous_start, split) > 0:
            candidates.append(split)
    if not candidates:
        return None
    for split in candidates:
        tokens = tail_tokens(thread, split, draft, overhead, ratio) + summary_tokens
        if tokens <= target:
            return split
    # even one turn passes the target: keep it, which compacts the most.
    return candidates[-1]


def carried_record(
    thread: Sequence[SmarterThreadMessage],
    previous: Optional[tuple[int, CompactionRecord]],
    kept_from: int,
    draft: _Draft,
    trigger: CompactionTrigger,
    tokens: tuple[int, int, int],
) -> CompactionRecord:
    """
    Return the record of a compaction that writes no new summary: it carries the previous one, if any.

    :param thread: The conversation's messages.
    :param previous: The newest compaction's note's place and record, or None.
    :param kept_from: The place of the first message that the requests send word for word.
    :param draft: The draft record: what is cleared and shortened.
    :param trigger: Why the conversation is compacted.
    :param tokens: The request's tokens before and after the compaction, and its limit.
    :returns: The record.
    """
    tokens_before, tokens_after, limit = tokens
    summary: Optional[str] = None
    summarized = 0
    if previous is not None:
        summary = previous[1].summary
        summarized = previous[1].summarized_messages
    record = CompactionRecord(
        trigger=trigger,
        kept_messages=len(thread) - kept_from,
        summary=summary,
        summarized_messages=summarized,
        cleared_tool_call_ids=ids_in(thread, kept_from, draft.cleared),
        trimmed_tool_call_ids=ids_in(thread, kept_from, draft.trimmed),
        trim_characters=draft.trim_characters,
        tokens_before=tokens_before,
        tokens_after=max(tokens_after, 0),
        context_limit=limit,
    )
    return record


def first_draft(previous: Optional[tuple[int, CompactionRecord]], tokens: int) -> _Draft:
    """
    Return the draft of a compaction's record that starts from the previous one's cleared and shortened results.

    :param previous: The newest compaction's note's place and record, or None.
    :param tokens: The request's tokens now.
    :returns: The draft.
    """
    if previous is None:
        draft = _Draft(tokens=tokens, cleared=[], trimmed=[], trim_characters=0)
        return draft
    record = previous[1]
    draft = _Draft(
        tokens=tokens,
        cleared=list(record.cleared_tool_call_ids),
        trimmed=list(record.trimmed_tool_call_ids),
        trim_characters=record.trim_characters,
    )
    return draft


def plan_compaction(
    thread: Sequence[SmarterThreadMessage],
    previous: Optional[tuple[int, CompactionRecord]],
    overhead: RequestSize,
    limit: int,
    ratio: float,
    settings: CompactionSettings,
    trigger: CompactionTrigger,
) -> Optional[CompactionPlan]:
    """
    Return how to compact a conversation, or None when its request is within the threshold and nothing is due.

    A conversation is compacted when its request passes the threshold, or, for an ``overflow``, whatever its size,
    since the model said that it was too long. See the module's description for the steps.

    :param thread: The conversation's messages, with Smarter's notes.
    :param previous: The newest compaction's note's place and record, or None.
    :param overhead: The size of what the request sends beyond the thread, e.g. its tools and the system prompt's
        additions.
    :param limit: The most tokens that the request may send.
    :param ratio: The characters of a token.
    :param settings: The compaction's settings.
    :param trigger: Why the conversation is compacted.
    :returns: The plan, or None when nothing is due, or nothing can be compacted.
    """
    previous_start = 0
    current_view: list[SmarterThreadMessage] = list(thread)
    if previous is not None:
        previous_start = kept_start(previous[0], previous[1])
        current_view = view_of(thread, previous[0], previous[1])
    tokens_before = estimated_tokens(llm_size(current_view) + overhead, ratio)
    threshold = int(limit * settings.threshold)
    if trigger == "threshold" and tokens_before <= threshold:
        return None
    target = int(threshold * TARGET_SHARE_OF_THRESHOLD)

    draft = first_draft(previous, tokens_before)
    starts = turn_starts(thread, previous_start)
    protected_start = recent_turns_start(starts, settings.keep_recent_turns, previous_start)
    if settings.clear_tool_results:
        clear_old_results(thread, previous_start, protected_start, draft, target, ratio)
    trim_oversized_results(thread, previous_start, draft, limit, ratio)

    summary_tokens = summary_token_budget(limit)
    split: Optional[int] = None
    if draft.tokens > target:
        split = choose_split(thread, starts, previous_start, settings, draft, overhead, (target, summary_tokens, ratio))
    if split is None:
        # nothing to summarize: send the conversation with what was cleared and shortened, if anything was.
        if draft.tokens >= tokens_before:
            return None
        tokens = (tokens_before, draft.tokens, limit)
        record = carried_record(thread, previous, previous_start, draft, trigger, tokens)
        plan = CompactionPlan(record=record, kept_from=previous_start)
        return plan

    tokens_after = tail_tokens(thread, split, draft, overhead, ratio) + summary_tokens
    record = carried_record(thread, previous, split, draft, trigger, (tokens_before, tokens_after, limit))
    summarized = record.summarized_messages + summarized_count(thread, previous_start, split)
    record = record.model_copy(update={"summarized_messages": summarized})
    plan = CompactionPlan(
        record=record,
        kept_from=split,
        summarize_from=previous_start,
        summarize_to=split,
        summary_tokens=summary_tokens,
    )
    return plan


__all__ = [
    "CompactionPlan",
    "CompactionSettings",
    "MAXIMUM_RESULT_SHARE",
    "MINIMUM_CLEARED_CHARACTERS",
    "TARGET_SHARE_OF_THRESHOLD",
    "llm_size",
    "plan_compaction",
    "recent_turns_start",
    "summary_token_budget",
    "turn_starts",
]
