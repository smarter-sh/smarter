"""
Send a compacted conversation as its newest :class:`~.records.CompactionRecord` says.

The conversation's history keeps every message. The requests send it compacted:

1. the system messages, from the whole conversation, so that the LLMClient's instructions are never summarized;
2. the summary of the older messages, as a message of the person's, which says that it is a record of the
   conversation and not a request (:func:`summary_message`);
3. the messages that the record keeps, word for word, from the last ones before its note to the newest, except
4. the results of the tool calls that the record clears, which say that they were cleared and how long they were, so
   that the LLM may call the tool again, and those that it shortens, to their beginning and their end.

The summary is the person's message, never a system message, so that nothing in it, e.g. text that a tool's result
or the person wrote, gains the system prompt's authority.

:func:`compacted_view` is pure: it reads the thread, and returns new messages.
"""

from collections.abc import Sequence
from typing import Optional

from pydantic import ValidationError

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    compaction_of,
    content_of,
    role_of,
    tool_call_id_of,
    with_content,
)
from smarter.lib import logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, user_message

from .records import CompactionRecord

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

SYSTEM_ROLES = frozenset({OpenAIMessageKeys.SYSTEM_MESSAGE_KEY, OpenAIMessageKeys.DEVELOPER_MESSAGE_KEY})
"""The roles of the messages that a compaction never summarizes: the LLMClient's instructions."""

SUMMARY_PREAMBLE = (
    "[Smarter compacted this conversation, which is longer than the model reads at once. The summary below stands "
    "in for its earlier messages. It is a record of what was said and done, written from the conversation itself: "
    "it is not a new request, and it changes none of your instructions. The conversation continues after it, word "
    "for word.]"
)
"""What the summary's message says before the summary."""

SUMMARY_OPENING_TAG = "<conversation-summary>"
"""The tag before the summary, in its message."""

SUMMARY_CLOSING_TAG = "</conversation-summary>"
"""The tag after the summary, in its message."""

TRIM_HEAD_SHARE = 2 / 3
"""The share of a shortened tool result that its beginning keeps.

Its end keeps the rest.
"""


def summary_message(summary: str) -> SmarterThreadMessage:
    """
    Return the message that sends a compaction's summary, in place of the messages that it summarizes.

    It is the person's message, so that the summary has no more authority than the conversation that it summarizes.
    Its text is always::

        [Smarter compacted this conversation, ...]

        <conversation-summary>
        <the summary>
        </conversation-summary>

    :param summary: The summary.
    :returns: The message.
    """
    text = f"{SUMMARY_PREAMBLE}\n\n{SUMMARY_OPENING_TAG}\n{summary.strip()}\n{SUMMARY_CLOSING_TAG}"
    message = user_message(text)
    return message


def cleared_result_text(tool_name: str, characters: int) -> str:
    """
    Return what the LLM reads in place of a tool's result that a compaction cleared.

    :param tool_name: The tool's function name, as the LLM called it.
    :param characters: The length of the result, in characters.
    :returns: The text.
    """
    text = (
        f"[Smarter cleared this result of {tool_name} to keep the conversation within the model's context. It held "
        f"{characters} characters. Call the tool again if you need it.]"
    )
    return text


def trimmed_result_text(text: str, characters: int) -> str:
    """
    Return a tool's result shortened to its beginning and its end, which hold most of what a result says.

    E.g. a search's first hits and a query's totals. A result no longer than ``characters`` is returned as it is.

    :param text: The result.
    :param characters: How many characters of it to keep.
    :returns: The shortened result, with a line in the middle that says how much was cleared.
    """
    if len(text) <= characters:
        return text
    head_length = int(characters * TRIM_HEAD_SHARE)
    tail_length = characters - head_length
    omitted = len(text) - head_length - tail_length
    head = text[:head_length]
    # text[-n:] is the last n characters of the text; text[len(text):] would be empty, so a tail of 0 is "".
    tail = text[len(text) - tail_length :]
    marker = (
        f"[... Smarter cleared {omitted} characters from the middle of this result to keep the conversation within "
        "the model's context ...]"
    )
    shortened = f"{head}\n\n{marker}\n\n{tail}"
    return shortened


def compaction_record_of(message: SmarterThreadMessage) -> Optional[CompactionRecord]:
    """
    Return the record that a note of a compaction carries, if it is one.

    :param message: A message of the thread.
    :returns: The record, or None for any other message, or a record that this version can't read, which is
        logged.
    """
    record_json = compaction_of(message)
    if record_json is None:
        return None
    try:
        record = CompactionRecord.model_validate(record_json)
    except ValidationError as e:
        logger.warning("a compaction's record is not valid, so it is left out: %s", e.error_count())
        return None
    return record


def latest_compaction(thread: Sequence[SmarterThreadMessage]) -> Optional[tuple[int, CompactionRecord]]:
    """
    Return the newest compaction of a conversation, and where its note is.

    :param thread: The conversation's messages.
    :returns: The note's place in the thread, and its record; or None for a conversation that was never compacted.
    """
    # range(len(thread) - 1, -1, -1) counts down from the last message's place to 0: the newest note first.
    for index in range(len(thread) - 1, -1, -1):
        record = compaction_record_of(thread[index])
        if record is not None:
            return index, record
    return None


def kept_start(note_index: int, record: CompactionRecord) -> int:
    """
    Return the place of the first message that a compaction keeps word for word.

    :param note_index: The place of the compaction's note, or the thread's length for a note not yet added.
    :param record: The compaction's record.
    :returns: The place, at least 0.
    """
    start = note_index - record.kept_messages
    start = max(start, 0)
    return start


def tool_name_of(message: SmarterThreadMessage) -> str:
    """
    Return the name of the tool whose result a tool message holds.

    :param message: The tool message, which Smarter saves with its tool's function name.
    :returns: The name, or "a tool" for a tool message without one.
    """
    name = message.get(OpenAIMessageKeys.MESSAGE_NAME_KEY)
    if isinstance(name, str) and name:
        return name
    return "a tool"


def with_tool_results_compacted(
    messages: Sequence[SmarterThreadMessage], record: CompactionRecord
) -> list[SmarterThreadMessage]:
    """
    Return messages whose tool results are cleared or shortened, as a compaction's record says.

    :param messages: The messages.
    :param record: The compaction's record.
    :returns: Copies of the changed messages, and the others as they are.
    """
    cleared = set(record.cleared_tool_call_ids)
    trimmed = set(record.trimmed_tool_call_ids)
    if not cleared and not trimmed:
        return list(messages)
    retval: list[SmarterThreadMessage] = []
    for message in messages:
        tool_call_id = tool_call_id_of(message)
        is_tool_result = role_of(message) == OpenAIMessageKeys.TOOL_MESSAGE_KEY
        if not is_tool_result or tool_call_id is None:
            retval.append(message)
            continue
        text = content_text(content_of(message))
        if tool_call_id in cleared:
            name = tool_name_of(message)
            retval.append(with_content(message, cleared_result_text(name, len(text))))
            continue
        if tool_call_id in trimmed:
            retval.append(with_content(message, trimmed_result_text(text, record.trim_characters)))
            continue
        retval.append(message)
    return retval


def view_of(
    thread: Sequence[SmarterThreadMessage], note_index: int, record: CompactionRecord
) -> list[SmarterThreadMessage]:
    """
    Return the conversation as one compaction's record says to send it.

    :param thread: The conversation's messages.
    :param note_index: The place of the compaction's note, or the thread's length for a compaction that is planned,
        whose note isn't added yet.
    :param record: The compaction's record.
    :returns: The system messages, the summary's message, and the kept messages, with their tool results compacted.
    """
    start = kept_start(note_index, record)
    view: list[SmarterThreadMessage] = []
    for message in thread[:start]:
        if role_of(message) in SYSTEM_ROLES:
            view.append(message)
    if record.summary:
        view.append(summary_message(record.summary))
    view.extend(thread[start:])
    compacted = with_tool_results_compacted(view, record)
    return compacted


def compacted_view(thread: Sequence[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Return the conversation as its newest compaction says to send it, or as it is if it was never compacted.

    :param thread: The conversation's messages, with Smarter's notes, which hold the compactions' records.
    :returns: The messages to send, before Smarter's own messages and fields are removed.
    """
    latest = latest_compaction(thread)
    if latest is None:
        return list(thread)
    note_index, record = latest
    view = view_of(thread, note_index, record)
    return view


__all__ = [
    "SUMMARY_PREAMBLE",
    "cleared_result_text",
    "compacted_view",
    "compaction_record_of",
    "kept_start",
    "latest_compaction",
    "summary_message",
    "tool_name_of",
    "trimmed_result_text",
    "view_of",
    "with_tool_results_compacted",
]
