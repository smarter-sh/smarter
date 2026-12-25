"""
The messages of a conversation's thread, as the harness keeps, saves and displays them.

A thread is mostly the OpenAI protocol's own messages, typed with the openai package's
``...MessageParam`` TypedDicts, never with JSON written by hand. Smarter adds three things. The
first two are typed in :mod:`smarter_types.messages`, which the platform shares with the Smarter
Python SDK, and are re-exported here:

- two roles of its own, ``smarter`` (a note about what the backend did) and ``smarter_error``
  (a failed prompt's error), which Smarter Chat displays and which are never sent to an LLM:
  :class:`~smarter_types.messages.SmarterNoteMessageParam` and
  :class:`~smarter_types.messages.SmarterErrorMessageParam`, built by :func:`note_message`.
- the ``name`` of a tool message, the tool that Smarter Chat displays:
  :class:`~smarter_types.messages.SmarterToolMessageParam`.
- seven bookkeeping fields, which only this module reads or writes, and which
  :func:`without_bookkeeping` removes:

  - ``smarter_is_new``, on every message, which says whether the message was added by the current prompt
    (:func:`is_new`, :func:`marked`);
  - ``smarter_message_id``, on each of the LLM's messages, which names it in a person's feedback
    (:func:`message_id_of`, :func:`identified`);
  - ``smarter_sent_at``, on every message, when it was added to the thread, which Smarter Chat displays
    (:func:`marked`, :func:`sent_at_of`);
  - ``smarter_usage``, on each of the LLM's messages that calls tools, the token counts of the model call that wrote
    it, with which a call that waited for the person is charged in the request that runs it (:func:`with_usage`,
    :func:`calling_message_usage`);
  - ``smarter_context``, on each of the LLM's messages, the size of the request that wrote it, in characters and in
    the prompt tokens that the provider counted, from which the harness learns how many characters a token of the
    conversation holds (:func:`with_context_size`, :func:`context_size_of`);
  - ``smarter_compaction``, on the note that announces a compaction of a long conversation, the record of what the
    requests send in place of its older messages (:func:`with_compaction`, :func:`compaction_of`);
  - ``smarter_attachments``, on a person's message, the files that they attached to it, which Smarter Chat displays
    in place of the message's parts (:func:`with_attachments`, :func:`attachments_of`, :func:`displayed`).

:func:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.messages.provider_messages`
turns a thread into the messages that are sent to an LLM provider.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Union, cast

from django.utils import timezone
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionContentPartParam,
    ChatCompletionMessageToolCallParam,
    ChatCompletionMessageToolCallUnionParam,
    ChatCompletionToolMessageParam,
)
from openai.types.chat.chat_completion_message_function_tool_call import Function
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
)
from openai.types.completion_usage import CompletionUsage
from smarter_types.messages import (
    SmarterErrorMessageParam,
    SmarterNoteMessageParam,
    SmarterNoteSource,
    SmarterThreadMessage,
    SmarterToolMessageParam,
)

from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import MessageContent, content_texts, tool_message


def note_message(
    content: str, role: str = OpenAIMessageKeys.SMARTER_MESSAGE_KEY, source: Optional[SmarterNoteSource] = None
) -> Union[SmarterNoteMessageParam, SmarterErrorMessageParam]:
    """
    Return a note, or an error, for Smarter Chat to display.

    :param content: The text.
    :param role: :attr:`OpenAIMessageKeys.SMARTER_MESSAGE_KEY` for a note, :attr:`OpenAIMessageKeys.SMARTER_ERROR_KEY`
        for an error.
    :param source: What wrote a note, e.g. ``interview``, which Smarter Chat displays in a style of its own, as the
        note's :attr:`OpenAIMessageKeys.SMARTER_SOURCE_KEY`. None for the platform's own notes.
    :returns: The message: a :class:`~smarter_types.messages.SmarterNoteMessageParam`, or a
        :class:`~smarter_types.messages.SmarterErrorMessageParam` for an error.
    :raises SmarterValueError: If the role is not one of Smarter's own.
    """
    if role not in OpenAIMessageKeys.smarter_roles:
        raise SmarterValueError(f"A note's role must be one of {sorted(OpenAIMessageKeys.smarter_roles)}, not {role}.")
    fields = {
        OpenAIMessageKeys.MESSAGE_ROLE_KEY: role,
        OpenAIMessageKeys.MESSAGE_CONTENT_KEY: content,
    }
    if source is not None:
        fields[OpenAIMessageKeys.SMARTER_SOURCE_KEY] = source
    # the roles are read from smarter_types at runtime, so type checkers can't see which one this is.
    if role == OpenAIMessageKeys.SMARTER_ERROR_KEY:
        error = cast(SmarterErrorMessageParam, fields)
        return error
    note = cast(SmarterNoteMessageParam, fields)
    return note


def tool_result_message(content: str, tool_call_id: str, name: str) -> SmarterToolMessageParam:
    """
    Return a tool's result, as the tool message that answers its tool call.

    :param content: The result, as the LLM reads it.
    :param tool_call_id: The id of the tool call that it answers.
    :param name: The tool's name, which Smarter Chat displays.
    :returns: The message.
    """
    result = tool_message(content, tool_call_id=tool_call_id)
    message = SmarterToolMessageParam(**result, name=name)
    return message


def role_of(message: SmarterThreadMessage) -> Optional[str]:
    """
    Return a message's role.

    :param message: The message.
    :returns: Its role, one of :attr:`OpenAIMessageKeys.all_roles`, or None for a message without one, which a
        client may send.
    """
    role = message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY)
    return role


def content_of(message: SmarterThreadMessage) -> MessageContent:
    """
    Return a message's content.

    :param message: The message.
    :returns: Its content: a text, a list of parts, or None, e.g. for an assistant message that only calls tools.
    """
    content = cast(MessageContent, message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY))
    return content


def tool_calls_of(message: SmarterThreadMessage) -> list[ChatCompletionMessageToolCallUnionParam]:
    """
    Return the tool calls of an assistant message.

    :param message: The message.
    :returns: Its tool calls, or an empty list for any other message, or an assistant message that calls none.
    """
    if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) != OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
        return []
    assistant = cast(ChatCompletionAssistantMessageParam, message)
    tool_calls = list(assistant.get(OpenAIMessageKeys.TOOL_CALLS_KEY) or [])
    return tool_calls


def tool_call_id_of(message: SmarterThreadMessage) -> Optional[str]:
    """
    Return the id of the tool call that a tool message answers.

    :param message: The message.
    :returns: The id, or None for any other message.
    """
    if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
        return None
    tool = cast(ChatCompletionToolMessageParam, message)
    tool_call_id = tool.get(OpenAIMessageKeys.TOOL_CALL_ID)
    return tool_call_id


def pending_tool_calls(messages: list[SmarterThreadMessage]) -> list[ChatCompletionMessageToolCallUnionParam]:
    """
    Return the tool calls of the thread's last tool round that no tool message answers yet.

    A tool round waits for its answers when a tool call needs the user's confirmation: the
    harness stops before that call, and the thread ends with the assistant message that called
    the tools, the answers to the calls before it, and Smarter's notes. A ``user`` or another
    ``assistant`` message after it means that the round is over.

    :param messages: The thread.
    :returns: The unanswered tool calls, in the order the LLM made them, or an empty list.
    """
    answered: set[str] = set()
    for message in reversed(messages):
        role = role_of(message)
        if role == OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            tool_call_id = tool_call_id_of(message)
            if tool_call_id:
                answered.add(tool_call_id)
            continue
        if role in OpenAIMessageKeys.smarter_roles:
            continue
        tool_calls = tool_calls_of(message)
        pending = []
        for tool_call in tool_calls:
            if tool_call[OpenAIMessageKeys.TOOL_CALL_ID_KEY] not in answered:
                pending.append(tool_call)
        return pending
    return []


def tool_rounds_since_user(messages: list[SmarterThreadMessage]) -> int:
    """
    Return how many tool rounds the LLM began since the thread's last user message.

    :param messages: The thread.
    :returns: The number of assistant messages that call tools after the last ``user`` message.
    """
    rounds = 0
    for message in reversed(messages):
        if role_of(message) == OpenAIMessageKeys.USER_MESSAGE_KEY:
            break
        if tool_calls_of(message):
            rounds += 1
    return rounds


def tool_results_since_user(messages: list[SmarterThreadMessage]) -> list[str]:
    """
    Return the names of the tools whose results entered the thread since its last user message.

    :param messages: The thread.
    :returns: The ``name`` of each ``tool`` message after the last ``user`` message, newest first. A tool message
        without a name is listed as an empty string.
    """
    names: list[str] = []
    for message in reversed(messages):
        role = role_of(message)
        if role == OpenAIMessageKeys.USER_MESSAGE_KEY:
            break
        if role != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            continue
        fields = cast(Mapping[str, object], message)
        name = fields.get(OpenAIMessageKeys.MESSAGE_NAME_KEY)
        names.append(str(name or ""))
    return names


def with_tool_calls(
    message: SmarterThreadMessage, tool_calls: list[ChatCompletionMessageToolCallUnionParam]
) -> SmarterThreadMessage:
    """
    Return a copy of an assistant message that calls only some of its tools.

    An assistant message without tool calls must have a content, so an empty one is given to a
    message that had none.

    :param message: The assistant message.
    :param tool_calls: The tool calls to keep. None removes them all.
    :returns: The copy.
    """
    assistant = dict(cast(ChatCompletionAssistantMessageParam, message))
    if tool_calls:
        assistant[OpenAIMessageKeys.TOOL_CALLS_KEY] = tool_calls
    else:
        assistant.pop(OpenAIMessageKeys.TOOL_CALLS_KEY, None)
        if assistant.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY) is None:
            assistant[OpenAIMessageKeys.MESSAGE_CONTENT_KEY] = ""
    copy = cast(SmarterThreadMessage, assistant)
    return copy


def with_tool_call(message: SmarterThreadMessage, replacement: ChatCompletionMessageToolCall) -> SmarterThreadMessage:
    """
    Return a copy of an assistant message in which one tool call, the one with the replacement's id, is replaced.

    E.g. a call whose arguments an arguments Guardrail redacted, so that the thread, a paused call's confirmation and
    the call itself all carry the redacted arguments.

    :param message: The assistant message.
    :param replacement: The tool call to put in place of the call with the same id.
    :returns: The copy, or a copy with the same calls if none has that id.
    """
    tool_calls: list[ChatCompletionMessageToolCallUnionParam] = []
    for tool_call in tool_calls_of(message):
        if tool_call[OpenAIMessageKeys.TOOL_CALL_ID_KEY] == replacement.id:
            replaced = cast(ChatCompletionMessageToolCallParam, replacement.model_dump(exclude_none=True))
            tool_calls.append(replaced)
            continue
        tool_calls.append(tool_call)
    copy = with_tool_calls(message, tool_calls)
    return copy


def with_arguments(tool_call: ChatCompletionMessageToolCall, arguments: str) -> ChatCompletionMessageToolCall:
    """
    Return a copy of a tool call with other arguments.

    :param tool_call: The call.
    :param arguments: The arguments, as the JSON text that the LLM writes.
    :returns: The copy.
    """
    function = Function(name=tool_call.function.name, arguments=arguments)
    copy = ChatCompletionMessageToolCall(id=tool_call.id, type=tool_call.type, function=function)
    return copy


def is_new(message: SmarterThreadMessage) -> bool:
    """
    Whether a message was added to the thread by the current prompt.

    :param message: The message.
    :returns: Its ``smarter_is_new`` field, or False if it has none.
    """
    fields = cast(Mapping[str, object], message)
    value = bool(fields.get(OpenAIMessageKeys.SMARTER_IS_NEW_KEY))
    return value


def is_marked(message: SmarterThreadMessage) -> bool:
    """
    Whether a message has the ``smarter_is_new`` field, whatever its value.

    :param message: The message.
    :returns: True if the message says whether it is new.
    """
    fields = cast(Mapping[str, object], message)
    value = OpenAIMessageKeys.SMARTER_IS_NEW_KEY in fields
    return value


def marked(message: SmarterThreadMessage, new: bool) -> SmarterThreadMessage:
    """
    Return a copy of a message, marked as added by the current prompt, or not.

    A message that the current prompt adds also gets the time, which it keeps from then on.

    :param message: The message.
    :param new: Whether it was added by the current prompt.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.SMARTER_IS_NEW_KEY] = new
    if new and not fields.get(OpenAIMessageKeys.SMARTER_SENT_AT_KEY):
        fields[OpenAIMessageKeys.SMARTER_SENT_AT_KEY] = timezone.now().isoformat(timespec="seconds")
    copy = cast(SmarterThreadMessage, fields)
    return copy


def with_content(
    message: SmarterThreadMessage, content: Union[str, list[ChatCompletionContentPartParam]]
) -> SmarterThreadMessage:
    """
    Return a copy of a message with another content, e.g. redacted, with instructions added, or without its images.

    :param message: The message.
    :param content: The new content: a text, or a list of parts.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.MESSAGE_CONTENT_KEY] = content
    copy = cast(SmarterThreadMessage, fields)
    return copy


def message_id_of(message: SmarterThreadMessage) -> str:
    """
    Return the id that Smarter gave one of the LLM's messages.

    :param message: The message.
    :returns: The id, or an empty string for a message without one: anybody else's, the LLMClient's introduction, and
        the messages of sessions that are older than the ids.
    """
    fields = cast(Mapping[str, object], message)
    value = fields.get(OpenAIMessageKeys.SMARTER_MESSAGE_ID_KEY)
    if isinstance(value, str):
        return value
    return ""


def identified(message: SmarterThreadMessage) -> SmarterThreadMessage:
    """
    Return a copy of one of the LLM's messages with a new id, or anybody else's message as it is.

    :param message: The message.
    :returns: The copy, or the message itself if it isn't the LLM's, or has an id.
    """
    if role_of(message) != OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
        return message
    if message_id_of(message):
        return message
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.SMARTER_MESSAGE_ID_KEY] = uuid.uuid4().hex
    copy = cast(SmarterThreadMessage, fields)
    return copy


def calling_message_id(messages: list[SmarterThreadMessage], tool_call_id: str) -> str:
    """
    Return the id of the LLM's message that made a tool call.

    :param messages: The thread.
    :param tool_call_id: The tool call's id.
    :returns: The message's id, or an empty string if no message made the call, or the message has no id.
    """
    for message in reversed(messages):
        for tool_call in tool_calls_of(message):
            if tool_call[OpenAIMessageKeys.TOOL_CALL_ID_KEY] == tool_call_id:
                return message_id_of(message)
    return ""


def with_usage(message: SmarterThreadMessage, usage: CompletionUsage) -> SmarterThreadMessage:
    """
    Return a copy of one of the LLM's messages with the token counts of the model call that wrote it.

    The field holds exactly three counts, as the provider reported them::

        {"prompt_tokens": 666, "completion_tokens": 23, "total_tokens": 689}

    :param message: The message.
    :param usage: The model call's usage, from its response.
    :returns: The copy.
    """
    counts = {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
    }
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.SMARTER_USAGE_KEY] = counts
    copy = cast(SmarterThreadMessage, fields)
    return copy


def calling_message_usage(messages: list[SmarterThreadMessage], tool_call_id: str) -> Optional[CompletionUsage]:
    """
    Return the token counts of the model call that made a tool call, as :func:`with_usage` kept them.

    :param messages: The thread.
    :param tool_call_id: The tool call's id.
    :returns: The counts, or None if no message made the call, or the message has none, e.g. a session's
        thread that is older than the field.
    """
    for message in reversed(messages):
        for tool_call in tool_calls_of(message):
            if tool_call[OpenAIMessageKeys.TOOL_CALL_ID_KEY] != tool_call_id:
                continue
            fields = cast(Mapping[str, object], message)
            counts = fields.get(OpenAIMessageKeys.SMARTER_USAGE_KEY)
            if not isinstance(counts, Mapping):
                return None
            usage = CompletionUsage.model_validate(counts)
            return usage
    return None


def without_bookkeeping(message: SmarterThreadMessage) -> SmarterThreadMessage:
    """
    Return a copy of a message without Smarter's bookkeeping fields, as an LLM provider expects it.

    :param message: The message.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields.pop(OpenAIMessageKeys.SMARTER_IS_NEW_KEY, None)
    fields.pop(OpenAIMessageKeys.SMARTER_MESSAGE_ID_KEY, None)
    fields.pop(OpenAIMessageKeys.SMARTER_SENT_AT_KEY, None)
    fields.pop(OpenAIMessageKeys.SMARTER_USAGE_KEY, None)
    fields.pop(OpenAIMessageKeys.SMARTER_CONTEXT_KEY, None)
    fields.pop(OpenAIMessageKeys.SMARTER_COMPACTION_KEY, None)
    fields.pop(OpenAIMessageKeys.SMARTER_ATTACHMENTS_KEY, None)
    copy = cast(SmarterThreadMessage, fields)
    return copy


@dataclass(frozen=True)
class ContextSize:
    """
    The size of one request to the LLM, in characters and in tokens, as :func:`with_context_size` keeps it.

    :param characters: The characters of the request's messages and tools, as
        :func:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.budget.request_size`
        counts them.
    :param prompt_tokens: The prompt tokens that the provider counted for the request.
    """

    characters: int
    prompt_tokens: int


def with_context_size(message: SmarterThreadMessage, size: ContextSize) -> SmarterThreadMessage:
    """
    Return a copy of one of the LLM's messages with the size of the request that wrote it.

    The field holds exactly two counts::

        {"characters": 52810, "prompt_tokens": 12904}

    :param message: The message.
    :param size: The request's size.
    :returns: The copy.
    """
    counts = {
        "characters": size.characters,
        "prompt_tokens": size.prompt_tokens,
    }
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.SMARTER_CONTEXT_KEY] = counts
    copy = cast(SmarterThreadMessage, fields)
    return copy


def context_size_of(message: SmarterThreadMessage) -> Optional[ContextSize]:
    """
    Return the size of the request that wrote one of the LLM's messages, as :func:`with_context_size` kept it.

    :param message: The message.
    :returns: The size, or None for a message without one, e.g. a person's, or the LLM's in a thread older than the
        field.
    """
    fields = cast(Mapping[str, object], message)
    counts = fields.get(OpenAIMessageKeys.SMARTER_CONTEXT_KEY)
    if not isinstance(counts, Mapping):
        return None
    characters = counts.get("characters")
    prompt_tokens = counts.get("prompt_tokens")
    if not isinstance(characters, int):
        return None
    if not isinstance(prompt_tokens, int):
        return None
    size = ContextSize(characters=characters, prompt_tokens=prompt_tokens)
    return size


def with_compaction(message: SmarterThreadMessage, record: Mapping[str, object]) -> SmarterThreadMessage:
    """
    Return a copy of a note with the record of the compaction that it announces.

    :param message: The note.
    :param record: The record, as JSON: a
        :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.records.CompactionRecord`
        dumped with ``mode="json"``.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.SMARTER_COMPACTION_KEY] = dict(record)
    copy = cast(SmarterThreadMessage, fields)
    return copy


def compaction_of(message: SmarterThreadMessage) -> Optional[Mapping[str, object]]:
    """
    Return the record of the compaction that a note announces, as :func:`with_compaction` kept it.

    :param message: A message of the thread.
    :returns: The record, as JSON, or None for a message that announces no compaction.
    """
    if role_of(message) != OpenAIMessageKeys.SMARTER_MESSAGE_KEY:
        return None
    fields = cast(Mapping[str, object], message)
    record = fields.get(OpenAIMessageKeys.SMARTER_COMPACTION_KEY)
    if not isinstance(record, Mapping):
        return None
    return record


def with_source(message: SmarterThreadMessage, source: str) -> SmarterThreadMessage:
    """
    Return a copy of a user message that the platform sent, or of a note, with what wrote it.

    :param message: The message.
    :param source: The source, e.g. ``team``. See :mod:`smarter.apps.backoffice.prompt.turns`.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.SMARTER_SOURCE_KEY] = source
    copy = cast(SmarterThreadMessage, fields)
    return copy


def with_sent_at(message: SmarterThreadMessage, sent_at: datetime) -> SmarterThreadMessage:
    """
    Return a copy of a message with the time when it was added to the conversation.

    :param message: The message.
    :param sent_at: The time.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.SMARTER_SENT_AT_KEY] = sent_at.isoformat(timespec="seconds")
    copy = cast(SmarterThreadMessage, fields)
    return copy


def sent_at_of(message: SmarterThreadMessage) -> Optional[datetime]:
    """
    Return when a message was added to the conversation.

    :param message: The message.
    :returns: The time, or None for a message that was saved before Smarter kept it.
    """
    fields = cast(Mapping[str, object], message)
    sent_at = fields.get(OpenAIMessageKeys.SMARTER_SENT_AT_KEY)
    if not isinstance(sent_at, str):
        return None
    try:
        return datetime.fromisoformat(sent_at)
    except ValueError:
        return None


def with_attachments(
    message: SmarterThreadMessage, attachments: Sequence[Mapping[str, object]]
) -> SmarterThreadMessage:
    """
    Return a copy of a person's message with the files that they attached to it.

    :param message: The message.
    :param attachments: The files, as JSON: each a
        :class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiAttachment` dumped with ``mode="json"``.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields[OpenAIMessageKeys.SMARTER_ATTACHMENTS_KEY] = [dict(attachment) for attachment in attachments]
    copy = cast(SmarterThreadMessage, fields)
    return copy


def attachments_of(message: SmarterThreadMessage) -> list[Mapping[str, object]]:
    """
    Return the files that a person attached to a message, as :func:`with_attachments` kept them.

    :param message: The message.
    :returns: The files, or an empty list.
    """
    fields = cast(Mapping[str, object], message)
    attachments = fields.get(OpenAIMessageKeys.SMARTER_ATTACHMENTS_KEY)
    if not isinstance(attachments, list):
        return []
    files = [attachment for attachment in attachments if isinstance(attachment, Mapping)]
    return files


def displayed(message: SmarterThreadMessage) -> SmarterThreadMessage:
    """
    Return a message as Smarter Chat displays it: what the person wrote, without the text and images of their files.

    :param message: The message.
    :returns: A copy whose content is the message's first text, for a message with files, or any other message as it is.
    """
    content = content_of(message)
    if not attachments_of(message) or isinstance(content, str):
        return message
    texts = content_texts(content)
    written = texts[0] if texts else ""
    copy = with_content(message, written)
    return copy


__all__ = [
    "ContextSize",
    "SmarterErrorMessageParam",
    "SmarterNoteMessageParam",
    "SmarterThreadMessage",
    "SmarterToolMessageParam",
    "attachments_of",
    "calling_message_id",
    "calling_message_usage",
    "compaction_of",
    "content_of",
    "context_size_of",
    "displayed",
    "identified",
    "is_new",
    "marked",
    "message_id_of",
    "note_message",
    "pending_tool_calls",
    "role_of",
    "sent_at_of",
    "tool_call_id_of",
    "tool_calls_of",
    "tool_result_message",
    "tool_results_since_user",
    "tool_rounds_since_user",
    "with_arguments",
    "with_attachments",
    "with_sent_at",
    "with_source",
    "with_compaction",
    "with_context_size",
    "with_tool_call",
    "with_tool_calls",
    "with_content",
    "with_usage",
    "without_bookkeeping",
]
