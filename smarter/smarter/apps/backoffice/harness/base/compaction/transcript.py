"""
Write the messages that a compaction summarizes as a transcript: plain text, one entry per message.

The LLM that writes the summary reads the conversation as a document, not as a conversation of its own: its request
has no tools, and no messages of the person's but the one that asks for the summary. So each message becomes a
labelled entry, e.g. ``Person:``, ``Assistant:``, ``Tool call:`` and ``Tool result:``, and the messages that it can't
read, e.g. an image, become a line that says what was there.

The summarizer reads every tool result in full, unless it is long: then it reads its beginning and its end, which hold
most of what a result says, e.g. a search's first hits and a query's totals. A result that a compaction cleared from
the requests is still in the transcript, so its facts reach the summary.

A transcript longer than what the summarizer may read in one request is cut into chunks, at entries, and summarized
one chunk after the other, each with the summary so far (:func:`transcript_chunks`).
"""

from collections.abc import Sequence

from openai.types.chat import ChatCompletionMessageToolCallUnion
from pydantic import TypeAdapter, ValidationError

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
    tool_calls_of,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import MessageContent

from .view import tool_name_of, trimmed_result_text

TOOL_RESULT_CHARACTERS = 4_000
"""The most characters of one tool result that the summarizer reads: its beginning and its end."""

TOOL_ARGUMENTS_CHARACTERS = 1_000
"""The most characters of one tool call's arguments that the summarizer reads."""

ENTRY_SEPARATOR = "\n\n"
"""What separates two entries of a transcript."""

TOOL_CALL_ADAPTER: TypeAdapter[ChatCompletionMessageToolCallUnion] = TypeAdapter(ChatCompletionMessageToolCallUnion)
"""Reads a tool call of an assistant message, a function's or a custom tool's, as the ``openai`` package's model."""


def content_entry_text(content: MessageContent) -> str:
    """
    Return a message's content as the text of a transcript's entry.

    :param content: The content: a text, a list of parts, or None.
    :returns: The text, then a line such as ``[image_url]`` for each part that isn't text.
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    texts: list[str] = []
    attachments: list[str] = []
    for part in content:
        if part["type"] == "text":
            texts.append(part["text"])
            continue
        # an image_url, an input_audio or a file: the summarizer reads that it was there.
        attachments.append(f"[{part['type']}]")
    text = "\n".join(texts + attachments)
    return text


def tool_call_entry(tool_call: object) -> str:
    """
    Return a tool call of the LLM's as a transcript's entry: the tool's name, and its arguments.

    :param tool_call: The tool call, as the assistant message holds it.
    :returns: The entry, e.g. ``Tool call: get_weather({"city": "Paris"})``.
    """
    try:
        parsed = TOOL_CALL_ADAPTER.validate_python(tool_call)
    except ValidationError:
        return "Tool call: a tool."
    if parsed.type == "function":
        name = parsed.function.name
        arguments = parsed.function.arguments
    else:
        name = parsed.custom.name
        arguments = parsed.custom.input
    arguments = trimmed_result_text(arguments, TOOL_ARGUMENTS_CHARACTERS)
    entry = f"Tool call: {name}({arguments})"
    return entry


def message_entries(message: SmarterThreadMessage) -> list[str]:
    """
    Return a message as the entries of a transcript.

    :param message: The message.
    :returns: Its entries: one for its text, and one for each tool call; none for a system message or a note of
        Smarter's, which a compaction never summarizes.
    """
    role = role_of(message)
    text = content_entry_text(content_of(message)).strip()
    entries: list[str] = []
    if role == OpenAIMessageKeys.USER_MESSAGE_KEY:
        entries.append(f"Person: {text}")
        return entries
    if role == OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
        if text:
            entries.append(f"Assistant: {text}")
        for tool_call in tool_calls_of(message):
            entries.append(tool_call_entry(tool_call))
        return entries
    if role == OpenAIMessageKeys.TOOL_MESSAGE_KEY:
        result = trimmed_result_text(text, TOOL_RESULT_CHARACTERS)
        entries.append(f"Tool result of {tool_name_of(message)}: {result}")
        return entries
    return entries


def transcript_entries(messages: Sequence[SmarterThreadMessage]) -> list[str]:
    """
    Return the entries of the messages that a compaction summarizes.

    :param messages: The messages, oldest first.
    :returns: The entries, oldest first.
    """
    entries: list[str] = []
    for message in messages:
        entries.extend(message_entries(message))
    return entries


def transcript_chunks(entries: Sequence[str], max_characters: int) -> list[str]:
    """
    Return a transcript cut into chunks that each fit in what the summarizer may read, at entries.

    An entry that alone is longer than a chunk is shortened to its beginning and its end.

    :param entries: The transcript's entries.
    :param max_characters: The most characters of a chunk.
    :returns: The chunks, oldest first; one for a transcript that fits.
    """
    chunks: list[str] = []
    current: list[str] = []
    current_length = 0
    for entry in entries:
        entry = trimmed_result_text(entry, max_characters)
        added = len(entry) + len(ENTRY_SEPARATOR)
        if current and current_length + added > max_characters:
            chunks.append(ENTRY_SEPARATOR.join(current))
            current = []
            current_length = 0
        current.append(entry)
        current_length += added
    if current:
        chunks.append(ENTRY_SEPARATOR.join(current))
    return chunks


__all__ = [
    "TOOL_RESULT_CHARACTERS",
    "content_entry_text",
    "message_entries",
    "tool_call_entry",
    "transcript_chunks",
    "transcript_entries",
]
