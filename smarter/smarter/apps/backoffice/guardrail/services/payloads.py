"""
The JSON that the guardrail pipeline scans and changes, of the openai types that it screens.

The pipeline takes and returns the openai package's own types (see
:mod:`smarter.lib.openai.messages`). Inside, it works on their JSON, so that a guardrail's
redaction can be written back to its place by path, e.g. ``[3].content`` or
``choices[0].message.content``.
"""

from collections.abc import Iterable
from typing import cast

from openai.types.chat import ChatCompletion, ChatCompletionToolMessageParam

from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
)
from smarter.lib.typing import SmarterDictType


def messages_payload(messages: Iterable[SmarterThreadMessage]) -> list[SmarterDictType]:
    """
    Return a request's messages as the JSON that the pipeline scans and changes.

    :param messages: The messages: OpenAI messages, or a conversation's thread, whose notes of
        Smarter's own no guardrail scans.
    :returns: A copy of the list, with a copy of each message.
    """
    payload = []
    for message in messages:
        payload.append(cast(SmarterDictType, dict(message)))
    return payload


def completion_payload(completion: ChatCompletion) -> SmarterDictType:
    """
    Return a chat completion as the JSON that the pipeline scans and changes.

    :param completion: The chat completion.
    :returns: Its JSON.
    """
    payload = completion.model_dump(mode="json")
    return payload


def tool_message_payload(message: ChatCompletionToolMessageParam) -> SmarterDictType:
    """
    Return a tool message as the JSON that the pipeline scans and changes.

    :param message: The tool message.
    :returns: A copy of it.
    """
    payload = cast(SmarterDictType, dict(message))
    return payload


__all__ = ["completion_payload", "messages_payload", "tool_message_payload"]
