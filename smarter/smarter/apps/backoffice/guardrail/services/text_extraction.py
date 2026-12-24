"""
Extract the text that guardrails scan from a chat completion request or response, and write guardrails' changes back.

Each stage screens an openai type, as JSON, so that a change can be written back to its place:

- Input guardrails scan a request's messages (:data:`~openai.types.chat.ChatCompletionMessageParam`),
  and of them the **latest user message**: what the user just said. They do not scan the
  LLMClient's own system prompt, which would make e.g. a prompt injection guardrail trigger on
  the operator's instructions, nor the earlier turns of the conversation, which were scanned
  when they were new.
- Output guardrails scan each choice's message content, and refusal, of a response
  (:class:`~openai.types.chat.ChatCompletion`).
- Tool guardrails scan a tool's result (:class:`~openai.types.chat.ChatCompletionToolMessageParam`),
  before it is added to the conversation.
- Definition guardrails scan what an MCP server says about a tool (:class:`mcp.types.Tool`): its title
  and description, and each title and description in its input schema, e.g.
  ``inputSchema.properties.city.description``; or the server's instructions (``instructions``).

A message's content may be a text, or a list of parts, of which the text parts are scanned.
Each segment has a path, e.g. ``[3].content`` or ``[3].content[0].text`` in a request's
messages, or ``choices[0].message.content`` in a response, so that redactions can be written
back to the right place.
"""

import copy
import re
from typing import Any, Optional, TypeVar, Union, cast

from openai.types.chat import (
    ChatCompletion,
    ChatCompletionMessageParam,
    ChatCompletionToolMessageParam,
)

from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailPayload,
    GuardrailStage,
    TextSegment,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType

PayloadT = TypeVar("PayloadT", SmarterDictType, list[SmarterDictType])
"""A payload: a request's messages (a list), or a chat completion, a tool message or a provider's body (a dict)."""


def extract_segments(payload: GuardrailPayload, stage: GuardrailStage) -> list[TextSegment]:
    """
    Return the text segments that guardrails scan, for a payload and stage.

    :param payload: A request's messages for the pre stage, a chat completion for the post stage,
        or a tool message for the tool stage, each as JSON.
    :param stage: Which side of the model call the payload is.
    :returns: The segments, in document order. Empty or non-text fields are omitted.
    """
    if stage == GuardrailStage.PRE:
        return extract_pre_segments(payload)
    if stage == GuardrailStage.TOOL:
        return extract_tool_segments(payload)
    if stage == GuardrailStage.DEFINITION:
        return extract_definition_segments(payload)
    if stage == GuardrailStage.ARGUMENTS:
        return extract_arguments_segments(payload)
    return extract_post_segments(payload)


def content_segments(content: Any, path: str) -> list[TextSegment]:
    """
    Return the segments of a message's content: a text, or a list of parts.

    The content comes from outside, so anything that is not text, or a text part, is skipped.

    :param content: The message's content: a text, a list of content parts, or anything else.
    :param path: The path of the content in the payload, e.g. ``[2].content``.
    :returns: A segment for a non-empty text, or one for each non-empty text part of a list.
        Empty for anything else.
    """
    if isinstance(content, str):
        if content:
            return [TextSegment(path=path, text=content)]
        return []
    segments = []
    if isinstance(content, list):
        for i, part in enumerate(content):
            if not isinstance(part, dict):
                continue
            if part.get("type") != "text":
                continue
            text = part.get("text")
            if isinstance(text, str) and text:
                segments.append(TextSegment(path=f"{path}[{i}].text", text=text))
    return segments


def latest_user_message_index(messages: list[ChatCompletionMessageParam]) -> int | None:
    """Return the index of the latest message whose role is user, or ``None``."""
    for i in range(len(messages) - 1, -1, -1):
        message = messages[i]
        if (
            isinstance(message, dict)
            and message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.USER_MESSAGE_KEY
        ):
            return i
    return None


def extract_pre_segments(payload: GuardrailPayload) -> list[TextSegment]:
    """Return the segments of the latest user message of a request's messages."""
    if not isinstance(payload, list):
        return []
    messages = cast(list[ChatCompletionMessageParam], payload)
    index = latest_user_message_index(messages)
    if index is None:
        return []
    message = messages[index]
    return content_segments(message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY), f"[{index}].content")


def extract_post_segments(payload: GuardrailPayload) -> list[TextSegment]:
    """Return the segments of each choice's message content, and refusal, of a chat completion."""
    if not isinstance(payload, dict):
        return []
    completion = ChatCompletion.model_validate(payload)
    segments: list[TextSegment] = []
    for i, choice in enumerate(completion.choices):
        message = choice.message
        segments.extend(content_segments(message.content, f"choices[{i}].message.content"))
        if message.refusal:
            segments.append(TextSegment(path=f"choices[{i}].message.refusal", text=message.refusal))
    return segments


def extract_tool_segments(payload: GuardrailPayload) -> list[TextSegment]:
    """Return the segments of a tool message's content."""
    if not isinstance(payload, dict):
        return []
    message = cast(ChatCompletionToolMessageParam, payload)
    return content_segments(message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY), "content")


DEFINITION_TEXT_KEYS = ("title", "description")
"""The keys of a tool definition, and of its input schema, whose text the LLM reads as prose."""


def schema_segments(node: Any, path: str) -> list[TextSegment]:
    """
    Return the segments of the titles and descriptions anywhere in a JSON Schema.

    A key that :func:`is_path_key` refuses, e.g. a property named ``a.b``, is skipped.

    :param node: The schema, or a part of it.
    :param path: The path of ``node`` in the payload, e.g. ``inputSchema``.
    :returns: The segments, in document order.
    """
    segments: list[TextSegment] = []
    if isinstance(node, list):
        for i, item in enumerate(node):
            segments.extend(schema_segments(item, f"{path}[{i}]"))
        return segments
    if not isinstance(node, dict):
        return segments
    for key, value in node.items():
        if not is_path_key(key):
            continue
        child_path = f"{path}.{key}"
        is_text = key in DEFINITION_TEXT_KEYS and isinstance(value, str)
        if is_text and value:
            segments.append(TextSegment(path=child_path, text=value))
            continue
        segments.extend(schema_segments(value, child_path))
    return segments


def extract_definition_segments(payload: GuardrailPayload) -> list[TextSegment]:
    """Return the segments of a tool's definition, or of a server's instructions."""
    if not isinstance(payload, dict):
        return []
    segments: list[TextSegment] = []
    instructions = payload.get("instructions")
    if isinstance(instructions, str) and instructions:
        segments.append(TextSegment(path="instructions", text=instructions))
    for key in DEFINITION_TEXT_KEYS:
        text = payload.get(key)
        if isinstance(text, str) and text:
            segments.append(TextSegment(path=key, text=text))
    segments.extend(schema_segments(payload.get("inputSchema"), "inputSchema"))
    return segments


def is_path_key(key: Any) -> bool:
    """
    Whether a JSON object's key can be part of a segment's path.

    A key that holds a dot or a bracket, e.g. a property named ``a.b``, would make a path that doesn't resolve
    back to its place, so a redaction couldn't be written back.

    :param key: The key.
    :returns: True for a string without a dot or a bracket.
    """
    if not isinstance(key, str):
        return False
    has_separator = "." in key or "[" in key or "]" in key
    return not has_separator


def value_segments(node: Any, path: str) -> list[TextSegment]:
    """
    Return a segment for each non-empty string anywhere in a JSON value.

    :param node: The value, or a part of it.
    :param path: The path of ``node`` in the payload, or an empty string for the payload itself.
    :returns: The segments, in document order. A value under a key that :func:`is_path_key` refuses is skipped.
    """
    segments: list[TextSegment] = []
    if isinstance(node, str):
        if node and path:
            segments.append(TextSegment(path=path, text=node))
        return segments
    if isinstance(node, list):
        for i, item in enumerate(node):
            segments.extend(value_segments(item, f"{path}[{i}]"))
        return segments
    if not isinstance(node, dict):
        return segments
    for key, value in node.items():
        if not is_path_key(key):
            continue
        child_path = f"{path}.{key}" if path else key
        segments.extend(value_segments(value, child_path))
    return segments


def extract_arguments_segments(payload: GuardrailPayload) -> list[TextSegment]:
    """
    Return the segments of a tool call's arguments: each string value, at any depth, e.g. ``filters[0].city``.

    Numbers and booleans aren't text, and aren't scanned.
    """
    if not isinstance(payload, dict):
        return []
    segments = value_segments(payload, "")
    return segments


def write_segment(payload: PayloadT, path: str, new_text: str) -> PayloadT:
    """
    Return a deep copy of the payload, with the text at ``path`` replaced.

    If ``path`` does not resolve, the copy is returned unchanged.
    """
    updated = copy.deepcopy(payload)
    node, key = resolve_path(updated, path)
    if node is not None and key is not None:
        node[key] = new_text
    return updated


def read_segment(payload: GuardrailPayload, path: str) -> str | None:
    """
    Return the text at ``path``, or ``None`` if it does not resolve to a string.

    :param payload: A request's messages, a chat completion or a tool message, as JSON.
    :param path: A ``[0].content``-style path.
    :returns: The string at ``path``, or None.
    """
    node, key = resolve_path(payload, path)
    if node is None:
        return None
    try:
        value = node[key]
    except (KeyError, IndexError, TypeError):
        return None
    return value if isinstance(value, str) else None


def resolve_path(payload: Any, path: str) -> tuple[Any, Optional[Union[str, int]]]:
    """
    Walk a ``[0].content`` or ``choices[0].message.content``-style path to its final container.

    :returns: ``(container, key)``, such that ``container[key]`` is the field that ``path``
        names, or ``(None, None)`` if the path does not resolve.
    """
    tokens = tokenize(path)
    if not tokens:
        return None, None
    node: Any = payload
    for token in tokens[:-1]:
        try:
            node = node[token]
        except (KeyError, IndexError, TypeError):
            return None, None
    return node, tokens[-1]


def tokenize(path: str) -> list[Union[str, int]]:
    """Split a dotted, bracketed path into its keys and indices, e.g. ``a[0].b`` into ``["a", 0, "b"]``."""
    tokens: list[Union[str, int]] = []
    for part in path.split("."):
        name, _, rest = part.partition("[")
        if name:
            tokens.append(name)
        for index in re.findall(r"(\d+)\]", "[" + rest if rest else ""):
            tokens.append(int(index))
    return tokens


__all__ = [
    "extract_arguments_segments",
    "extract_definition_segments",
    "extract_segments",
    "read_segment",
    "resolve_path",
    "write_segment",
    "latest_user_message_index",
]
