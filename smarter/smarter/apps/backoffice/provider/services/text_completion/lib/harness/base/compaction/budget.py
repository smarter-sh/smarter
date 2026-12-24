"""
Estimate how many tokens a request holds, before it is sent.

Smarter can't count tokens exactly: each vendor's tokenizer is its own, and some are not public. It doesn't need to.
It counts the request's characters, which is fast and exact, and turns them into tokens with a ratio of characters per
token. The ratio is learned from the conversation itself: every answer of the LLM keeps the size of the request that
wrote it, in characters and in the prompt tokens that the provider counted (``smarter_context``, see
:func:`~smarter.apps.backoffice.provider.services.text_completion.lib.thread.with_context_size`), so the newest one
says how many characters a token of this conversation holds, in its language, with its tools, on this model. English
prose holds about four characters a token, JSON about three, and Chinese or Japanese about one. Until an answer
says, the ratio is :data:`DEFAULT_CHARACTERS_PER_TOKEN`, which overestimates the tokens of most conversations, and so
compacts a little early rather than late.

An image costs the same tokens whatever its size in characters (a data url is long), so it is counted apart, as
:data:`IMAGE_TOKENS`.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Optional, cast

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    context_size_of,
    role_of,
    tool_call_id_of,
    tool_calls_of,
)
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import MessageContent
from smarter.lib.typing import SmarterDictType

DEFAULT_CHARACTERS_PER_TOKEN = 3.0
"""The characters of a token, until the conversation's answers say: fewer than English prose holds, to be safe."""

MINIMUM_CHARACTERS_PER_TOKEN = 1.0
"""The fewest characters of a token that a measurement may give, about what Chinese or Japanese text holds."""

MAXIMUM_CHARACTERS_PER_TOKEN = 6.0
"""The most characters of a token that a measurement may give.

More would mean a provider that counts tokens wrongly, and would let a request grow past the window.
"""

CALIBRATION_MINIMUM_TOKENS = 500
"""The fewest prompt tokens of a request whose size teaches the ratio.

A smaller one is mostly the fixed tokens that a provider adds to every request, and gives a ratio that is too low.
"""

IMAGE_TOKENS = 1_600
"""The tokens of an image or a recording in a request: about what the largest image costs on Anthropic's models."""

MESSAGE_OVERHEAD_CHARACTERS = 16
"""The characters that each message adds to a request beyond its text: its role, and the vendor's separators."""


@dataclass(frozen=True)
class RequestSize:
    """
    The size of a request, or of a part of one, as :func:`estimated_tokens` counts it.

    :param characters: The characters of its text: the messages' content, tool calls and ids, and the tools'
        definitions.
    :param images: How many images and recordings it holds, which cost :data:`IMAGE_TOKENS` each.
    """

    characters: int = 0
    images: int = 0

    def __add__(self, other: "RequestSize") -> "RequestSize":
        """
        Return the size of two parts of a request together.

        :param other: The other part.
        :returns: The sum.
        """
        total = RequestSize(characters=self.characters + other.characters, images=self.images + other.images)
        return total


def content_size(content: MessageContent) -> RequestSize:
    """
    Return the size of a message's content: its text, and its images, recordings and files.

    :param content: The content: a text, a list of parts, or None.
    :returns: Its size: the text's characters, and one image for each part that isn't text.
    """
    if content is None:
        return RequestSize()
    if isinstance(content, str):
        size = RequestSize(characters=len(content))
        return size
    size = RequestSize()
    for part in content:
        if part["type"] == "text":
            size = size + RequestSize(characters=len(part["text"]))
            continue
        # an image_url, an input_audio or a file: a fixed number of tokens, whatever the length of its data url.
        size = size + RequestSize(images=1)
    return size


def message_size(message: SmarterThreadMessage) -> RequestSize:
    """
    Return the size of one message of a request.

    :param message: The message.
    :returns: Its size: its text, its tool calls and its tool call id, plus :data:`MESSAGE_OVERHEAD_CHARACTERS`, and
        its images.
    """
    size = RequestSize(characters=MESSAGE_OVERHEAD_CHARACTERS)
    size = size + content_size(content_of(message))
    tool_calls = tool_calls_of(message)
    if tool_calls:
        size = size + RequestSize(characters=len(json.dumps(tool_calls)))
    tool_call_id = tool_call_id_of(message)
    if tool_call_id:
        size = size + RequestSize(characters=len(tool_call_id))
    return size


def messages_size(messages: Iterable[SmarterThreadMessage]) -> RequestSize:
    """
    Return the size of a request's messages.

    :param messages: The messages.
    :returns: Their size together.
    """
    size = RequestSize()
    for message in messages:
        size = size + message_size(message)
    return size


def tools_size(tools: Optional[Sequence[SmarterDictType]]) -> RequestSize:
    """
    Return the size of the tools that a request offers the LLM: their definitions, which every request sends again.

    :param tools: The tools' definitions, as the request sends them, or None.
    :returns: Their size.
    """
    if not tools:
        return RequestSize()
    size = RequestSize(characters=len(json.dumps(list(tools))))
    return size


def request_size(
    messages: Iterable[SmarterThreadMessage], tools: Optional[Sequence[SmarterDictType]] = None
) -> RequestSize:
    """
    Return the size of a whole request: its messages and its tools.

    :param messages: The request's messages.
    :param tools: The request's tools, or None.
    :returns: The size.
    """
    size = messages_size(messages) + tools_size(tools)
    return size


def characters_per_token(thread: Sequence[SmarterThreadMessage]) -> float:
    """
    Return how many characters a token of a conversation holds, from the size of its newest answer's request.

    :param thread: The conversation's messages.
    :returns: The ratio, between :data:`MINIMUM_CHARACTERS_PER_TOKEN` and :data:`MAXIMUM_CHARACTERS_PER_TOKEN`, or
        :data:`DEFAULT_CHARACTERS_PER_TOKEN` when no answer of a large enough request says.
    """
    # reversed(): the newest answer first, whose request is the most like the next one.
    for message in reversed(thread):
        if role_of(message) != OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY:
            continue
        size = context_size_of(message)
        if size is None:
            continue
        if size.prompt_tokens < CALIBRATION_MINIMUM_TOKENS:
            continue
        ratio = size.characters / size.prompt_tokens
        ratio = max(ratio, MINIMUM_CHARACTERS_PER_TOKEN)
        ratio = min(ratio, MAXIMUM_CHARACTERS_PER_TOKEN)
        return ratio
    return DEFAULT_CHARACTERS_PER_TOKEN


def estimated_tokens(size: RequestSize, ratio: float) -> int:
    """
    Return the tokens that a request, or a part of one, holds.

    :param size: Its size.
    :param ratio: The characters of a token, from :func:`characters_per_token`.
    :returns: The tokens, rounded up.
    """
    # math.ceil() rounds up, e.g. 10.2 to 11: an estimate errs toward more tokens.
    text_tokens = math.ceil(size.characters / ratio)
    image_tokens = size.images * IMAGE_TOKENS
    tokens = text_tokens + image_tokens
    return tokens


def characters_for_tokens(tokens: int, ratio: float) -> int:
    """
    Return the characters of text that a number of tokens holds.

    :param tokens: The tokens.
    :param ratio: The characters of a token, from :func:`characters_per_token`.
    :returns: The characters, rounded down.
    """
    characters = int(tokens * ratio)
    return characters


def as_thread_messages(messages: Iterable[object]) -> list[SmarterThreadMessage]:
    """
    Return a request's messages as the thread's type, to measure them.

    A request's messages are the OpenAI protocol's ``...Param`` dictionaries, which the thread's type includes.

    :param messages: The messages of a request's keyword arguments.
    :returns: The same messages.
    """
    thread_messages = [cast(SmarterThreadMessage, message) for message in messages]
    return thread_messages


__all__ = [
    "CALIBRATION_MINIMUM_TOKENS",
    "DEFAULT_CHARACTERS_PER_TOKEN",
    "IMAGE_TOKENS",
    "RequestSize",
    "as_thread_messages",
    "characters_for_tokens",
    "characters_per_token",
    "content_size",
    "estimated_tokens",
    "message_size",
    "messages_size",
    "request_size",
    "tools_size",
]
