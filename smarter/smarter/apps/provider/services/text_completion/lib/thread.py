"""
The messages of a conversation's thread, as the harness keeps, saves and displays them.

A thread is mostly the OpenAI protocol's own messages, typed with the openai package's
``...MessageParam`` TypedDicts, never with JSON written by hand. Smarter adds three things, each
typed here:

- two roles of its own, ``smarter`` (a note about what the backend did) and ``smarter_error``
  (a failed prompt's error), which Smarter Chat displays and which are never sent to an LLM:
  :class:`SmarterNoteMessageParam`.
- the ``name`` of a tool message, the tool that Smarter Chat displays:
  :class:`SmarterToolMessageParam`.
- a bookkeeping field on every message, ``smarter_is_new``, which says whether the message was
  added by the current prompt. Only this module reads or writes it: :func:`is_new`, :func:`marked`
  and :func:`without_bookkeeping`.

:func:`~smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.messages.provider_messages`
turns a thread into the messages that are sent to an LLM provider.
"""

from collections.abc import Mapping
from typing import Literal, Optional, TypedDict, Union, cast

from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionMessageToolCallUnionParam,
    ChatCompletionRole,
    ChatCompletionToolMessageParam,
)
from typing_extensions import Required

from smarter.apps.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.lib.openai.messages import MessageContent

SmarterNoteRole = Literal["smarter", "smarter_error"]
"""The roles that Smarter adds to a thread: a note, and an error.

Never sent to an LLM.
"""


class SmarterNoteMessageParam(TypedDict, total=False):
    """A message that Smarter adds to a thread for Smarter Chat to display, and never sends to an LLM."""

    role: Required[SmarterNoteRole]
    content: Required[str]


class SmarterToolMessageParam(ChatCompletionToolMessageParam, total=False):
    """A tool message, with the name of the tool, which Smarter Chat displays."""

    name: str


ThreadRole = Union[ChatCompletionRole, SmarterNoteRole]
"""The role of a thread's message: one of the OpenAI protocol's, or one of Smarter's own."""

CLIENT_ROLES: frozenset[ThreadRole] = frozenset(("system", "user", "assistant", "tool", "smarter", "smarter_error"))
"""The roles that a client may send in a thread: the OpenAI protocol's that Smarter supports, and its own."""

SmarterThreadMessage = Union[ChatCompletionMessageParam, SmarterToolMessageParam, SmarterNoteMessageParam]
"""A message of a thread: an OpenAI message, or one of Smarter's own."""


def note_message(content: str, role: SmarterNoteRole = "smarter") -> SmarterNoteMessageParam:
    """
    Return a note, or an error, for Smarter Chat to display.

    :param content: The text.
    :param role: ``smarter`` for a note, ``smarter_error`` for an error.
    :returns: The message.
    """
    message = SmarterNoteMessageParam(role=role, content=content)
    return message


def tool_result_message(content: str, tool_call_id: str, name: str) -> SmarterToolMessageParam:
    """
    Return a tool's result, as the tool message that answers its tool call.

    :param content: The result, as the LLM reads it.
    :param tool_call_id: The id of the tool call that it answers.
    :param name: The tool's name, which Smarter Chat displays.
    :returns: The message.
    """
    message = SmarterToolMessageParam(role="tool", tool_call_id=tool_call_id, content=content, name=name)
    return message


def role_of(message: SmarterThreadMessage) -> Optional[ThreadRole]:
    """
    Return a message's role.

    :param message: The message.
    :returns: Its role, e.g. ``user``, or None for a message without one, which a client may send.
    """
    role = message.get("role")
    return role


def content_of(message: SmarterThreadMessage) -> MessageContent:
    """
    Return a message's content.

    :param message: The message.
    :returns: Its content: a text, a list of parts, or None, e.g. for an assistant message that only calls tools.
    """
    content = cast(MessageContent, message.get("content"))
    return content


def tool_calls_of(message: SmarterThreadMessage) -> list[ChatCompletionMessageToolCallUnionParam]:
    """
    Return the tool calls of an assistant message.

    :param message: The message.
    :returns: Its tool calls, or an empty list for any other message, or an assistant message that calls none.
    """
    if message.get("role") != "assistant":
        return []
    assistant = cast(ChatCompletionAssistantMessageParam, message)
    tool_calls = list(assistant.get("tool_calls") or [])
    return tool_calls


def tool_call_id_of(message: SmarterThreadMessage) -> Optional[str]:
    """
    Return the id of the tool call that a tool message answers.

    :param message: The message.
    :returns: The id, or None for any other message.
    """
    if message.get("role") != "tool":
        return None
    tool = cast(ChatCompletionToolMessageParam, message)
    tool_call_id = tool.get("tool_call_id")
    return tool_call_id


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
        assistant["tool_calls"] = tool_calls
    else:
        assistant.pop("tool_calls", None)
        if assistant.get("content") is None:
            assistant["content"] = ""
    copy = cast(SmarterThreadMessage, assistant)
    return copy


def is_new(message: SmarterThreadMessage) -> bool:
    """
    Whether a message was added to the thread by the current prompt.

    :param message: The message.
    :returns: Its ``smarter_is_new`` field, or False if it has none.
    """
    fields = cast(Mapping[str, object], message)
    value = bool(fields.get(_InternalKeys.SMARTER_IS_NEW))
    return value


def is_marked(message: SmarterThreadMessage) -> bool:
    """
    Whether a message has the ``smarter_is_new`` field, whatever its value.

    :param message: The message.
    :returns: True if the message says whether it is new.
    """
    fields = cast(Mapping[str, object], message)
    value = _InternalKeys.SMARTER_IS_NEW in fields
    return value


def marked(message: SmarterThreadMessage, new: bool) -> SmarterThreadMessage:
    """
    Return a copy of a message, marked as added by the current prompt, or not.

    :param message: The message.
    :param new: Whether it was added by the current prompt.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields[_InternalKeys.SMARTER_IS_NEW] = new
    copy = cast(SmarterThreadMessage, fields)
    return copy


def with_content(message: SmarterThreadMessage, content: str) -> SmarterThreadMessage:
    """
    Return a copy of a message with another text as its content, e.g. redacted, or with instructions added.

    :param message: The message.
    :param content: The new content.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields["content"] = content
    copy = cast(SmarterThreadMessage, fields)
    return copy


def without_bookkeeping(message: SmarterThreadMessage) -> SmarterThreadMessage:
    """
    Return a copy of a message without Smarter's bookkeeping field, as an LLM provider expects it.

    :param message: The message.
    :returns: The copy.
    """
    fields = dict(cast(Mapping[str, object], message))
    fields.pop(_InternalKeys.SMARTER_IS_NEW, None)
    copy = cast(SmarterThreadMessage, fields)
    return copy


__all__ = [
    "SmarterNoteMessageParam",
    "SmarterNoteRole",
    "SmarterThreadMessage",
    "SmarterToolMessageParam",
    "ThreadRole",
    "content_of",
    "is_new",
    "marked",
    "note_message",
    "role_of",
    "tool_call_id_of",
    "tool_calls_of",
    "tool_result_message",
    "with_tool_calls",
    "with_content",
    "without_bookkeeping",
]
