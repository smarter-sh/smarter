"""
The messages of a conversation, as they are sent to the LLM provider.

A session's saved history holds more than the LLM may read: Smarter's own messages (``smarter`` and
``smarter_error``: notes, errors and what the guardrails did), which only the chat displays, and Smarter's own fields
on each message (``smarter_is_new``, ``smarter_message_id``, ``smarter_usage``, ``smarter_context``,
``smarter_compaction`` and ``smarter_attachments``). A provider would reject either. :func:`provider_messages` is the one place that removes
them, for every request that Smarter sends, and for the request body that the workbench downloads. It also:

- sends a compacted conversation as its newest compaction says: its summary in place of its older messages, and its
  old tool results cleared (:mod:`~.compaction.view`);
- adds :data:`~.const.MARKDOWN_SYSTEM_PROMPT` to the system prompt;
- leaves the oldest turns out of a conversation that is still too long, past ``max_characters``;
- pairs every tool call with its result, as the providers require;
- shows the images that the person attached to their recent messages, and a note in place of the older ones
  (:mod:`~smarter.apps.backoffice.llmtool.attachments.view`).

:func:`add_to_system_prompt` adds instructions to one request's system prompt only, e.g. the Interview's. The
messages that it returns are copies, so the saved history never changes.
"""

from collections.abc import Sequence
from typing import cast

from openai.types.chat import ChatCompletionMessageParam

from smarter.apps.backoffice.llmtool.attachments.view import (
    older_images_as_notes,
    with_opened_images,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
    with_content,
    without_bookkeeping,
)
from smarter.apps.backoffice.provider.services.text_completion.utils import (
    cap_message_history,
    pair_tool_messages,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, system_message

from .compaction.view import compacted_view
from .const import (
    MARKDOWN_SYSTEM_PROMPT,
    MAX_HISTORY_CHARACTERS,
)

OPENAI_ROLES = frozenset({"system", "developer", "user", "assistant", "tool", "function"})
"""The roles of the OpenAI protocol's messages, :data:`~openai.types.chat.ChatCompletionRole`.

Smarter's own aren't sent.
"""


def add_to_system_prompt(messages: list[SmarterThreadMessage], text: str) -> list[SmarterThreadMessage]:
    """
    Add instructions to a request's system prompt, for this request only.

    The text is appended to the first system message, unless it is already there, or is the system message of a
    thread that has none. The changed message is a copy, so the conversation's history is unchanged.

    :param messages: The request's messages.
    :param text: The instructions.
    :returns: The request's messages, with the instructions.
    """
    for i, message in enumerate(messages):
        if role_of(message) == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
            content = content_text(content_of(message))
            if text not in content:
                messages[i] = with_content(message, f"{content}\n\n{text}".strip())
            return messages
    return [system_message(text), *messages]


def add_markdown_system_prompt(messages: list[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
    """
    Tell the LLM that its responses may use Markdown.

    :data:`MARKDOWN_SYSTEM_PROMPT` is added with :func:`add_to_system_prompt`.

    :param messages: The request's messages.
    :type messages: list[SmarterThreadMessage]

    :returns: The request's messages, with the Markdown instructions.
    :rtype: list[SmarterThreadMessage]
    """
    return add_to_system_prompt(messages, MARKDOWN_SYSTEM_PROMPT)


def provider_messages(
    messages: Sequence[SmarterThreadMessage], max_characters: int = MAX_HISTORY_CHARACTERS
) -> list[ChatCompletionMessageParam]:
    """
    Return a conversation's messages as they are sent to the LLM provider.

    The conversation's history holds Smarter's own messages and fields, which are only displayed
    in the chat, and which an OpenAI-compatible api would reject. This is the one place that
    removes them, for every request that Smarter sends, and for the request that the workbench
    downloads (see :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.request_response.completion.RequestResponseMixin.provider_request`):

    - a compacted conversation is sent as its newest compaction's record says, which a note of Smarter's carries
      (:func:`~.compaction.view.compacted_view`).
    - only the messages whose role is one of the OpenAI protocol's are kept, so the ``smarter``
      and ``smarter_error`` messages are left out.
    - Smarter's own fields, e.g. ``smarter_is_new`` and ``smarter_message_id``, are removed.
    - :data:`MARKDOWN_SYSTEM_PROMPT` is added to the system prompt.
    - the oldest turns are left out of a conversation that is still longer than ``max_characters``.
    - every tool call is paired with its reply.
    - an image of an older message is replaced by a note, and the images that the LLM opened again are shown.

    The messages are copies, so the conversation's history is unchanged.

    :param messages: The conversation's messages, as they are saved in its history.
    :type messages: Sequence[SmarterThreadMessage]
    :param max_characters: The most characters of the conversation to send: a prompt's limit of tokens, in
        characters (see :meth:`~.compaction.mixin.CompactionMixin.history_character_limit`), or
        :data:`MAX_HISTORY_CHARACTERS` for a caller without one.
    :returns: The request's messages.
    :rtype: list[ChatCompletionMessageParam]
    """
    retval: list[SmarterThreadMessage] = []
    for message in compacted_view(messages):
        if role_of(message) not in OPENAI_ROLES:
            continue
        retval.append(without_bookkeeping(message))
    retval = add_markdown_system_prompt(retval)
    retval = cap_message_history(retval, max_characters)
    # the thread may come from the client, which keeps the tool replies but not the
    # assistant's tool_calls, and OpenAI refuses a tool reply without its tool call.
    retval = pair_tool_messages(retval)
    # the person's recent images are sent, and those that the LLM opened again.
    retval = older_images_as_notes(retval)
    retval = with_opened_images(retval)
    # only the OpenAI protocol's roles are left.
    openai_messages = cast(list[ChatCompletionMessageParam], retval)
    return openai_messages
