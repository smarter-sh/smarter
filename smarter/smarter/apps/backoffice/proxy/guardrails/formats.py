"""
Where the text that a Proxy's guardrails screen is, in each provider API's requests and answers.

A Proxy relays a provider's own API, so the text of a prompt, and of its answer, is wherever that API keeps it. This
module knows the API families that carry a conversation, and for each one:

- :func:`request_segments`: the text of the caller's **latest user message**, as the guardrails of an LLMClient scan it,
  not the system prompt nor the earlier turns.
- :func:`response_segments`: the text of the answer, in a whole (not streamed) response.
- :func:`stream_slots`: the text of the answer in a server-sent event stream, which arrives in pieces: one
  :class:`StreamSlot` for each choice, content part or candidate, whose pieces add up to its text.
- :func:`vendor_error`: an error in the family's own format, which its SDKs raise like any refusal of the provider.

Each :class:`~smarter.apps.backoffice.provider.services.text_completion.contracts.TextSegment` has the path of its text
in the provider's JSON, e.g. ``messages[3].content[0].text``, so that a redaction can be written back where it was
found, with :func:`~smarter.apps.backoffice.guardrail.services.text_extraction.write_segment`.

Paths of other families, e.g. ``embeddings``, ``models`` or ``messages/count_tokens``, carry no conversation, and are
not screened: :func:`api_family` returns None for them.
"""

import json as std_json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    TextSegment,
)
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

USER_ROLE = "user"
"""The role of the caller's messages."""

CHAT_PART_TYPES = ("text",)
"""The types of the content parts of an OpenAI chat message, or an Anthropic message, that hold text."""

RESPONSES_INPUT_PART_TYPES = ("input_text", "text")
"""The types of the content parts of an OpenAI Responses api input message that hold text."""

GUARDRAIL_ERROR_CODE = "content_filter"
"""The ``code`` of the error that the Proxy returns when a guardrail blocks a request or an answer."""


class ApiFamily(str, Enum):
    """The provider APIs whose requests and answers a Proxy's guardrails screen."""

    OPENAI_CHAT = "openai_chat"
    """OpenAI's Chat Completions api, ``chat/completions``, which most providers also offer."""

    OPENAI_COMPLETIONS = "openai_completions"
    """OpenAI's legacy Completions api, ``completions``."""

    OPENAI_RESPONSES = "openai_responses"
    """OpenAI's Responses api, ``responses``."""

    ANTHROPIC_MESSAGES = "anthropic_messages"
    """Anthropic's Messages api, ``messages``."""

    GEMINI = "gemini"
    """Google Gemini's ``models/<model>:generateContent`` and ``models/<model>:streamGenerateContent``."""


def api_family(path: str) -> Optional[ApiFamily]:
    """
    Return the API family of a Proxy's path, relative to its base URL.

    :param path: The path, e.g. ``chat/completions`` or ``models/gemini-2.5-flash:generateContent``.
    :returns: The family, or None for a path that carries no conversation, e.g. ``embeddings``.
    """
    normalized = (path or "").strip("/")
    last_segment = normalized.rsplit("/", 1)[-1]
    if normalized == "chat/completions" or normalized.endswith("/chat/completions"):
        return ApiFamily.OPENAI_CHAT
    if last_segment == "completions":
        return ApiFamily.OPENAI_COMPLETIONS
    if last_segment == "responses":
        return ApiFamily.OPENAI_RESPONSES
    if last_segment == "messages":
        return ApiFamily.ANTHROPIC_MESSAGES
    if last_segment.endswith(":generateContent") or last_segment.endswith(":streamGenerateContent"):
        return ApiFamily.GEMINI
    return None


def parse_json(content: bytes) -> Any:
    """
    Parse the JSON body of a request or a response.

    :param content: The body.
    :returns: The parsed JSON, or None if the body is empty or not JSON.
    """
    if not content:
        return None
    try:
        retval = json.loads(content)
    except (ValueError, TypeError):
        return None
    return retval


def compact_json(value: Any) -> str:
    """
    Serialize a value as JSON on one line, without spaces, as providers send it.

    An event's ``data:`` must be one line, and :func:`smarter.lib.json.dumps` indents.

    :param value: The value.
    :returns: Its JSON.
    """
    text = std_json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return text


###############################################################################
# Text
###############################################################################
def text_parts(content: Any, path: str, part_types: Optional[tuple[str, ...]]) -> list[TextSegment]:
    """
    Return the segments of a message's content, which is a string or a list of parts.

    :param content: The content: a string, a list of parts, or anything else.
    :param path: The path of ``content`` in the JSON, e.g. ``messages[2].content``.
    :param part_types: The ``type`` of the parts that hold text, or None for parts that have no type, e.g. Gemini's,
        which hold text when they have a ``text``.
    :returns: A segment for a non-empty string, or one for each non-empty text part of a list. Empty for anything else.
    """
    if isinstance(content, str):
        if content:
            return [TextSegment(path=path, text=content)]
        return []
    segments: list[TextSegment] = []
    if not isinstance(content, list):
        return segments
    for i, part in enumerate(content):
        if not isinstance(part, dict):
            continue
        text = part.get("text")
        if not isinstance(text, str) or not text:
            continue
        if part_types is not None and part.get("type") not in part_types:
            continue
        segments.append(TextSegment(path=f"{path}[{i}].text", text=text))
    return segments


def latest_user_index(items: Any, default_role: Optional[str] = None) -> Optional[int]:
    """
    Return the index of the latest item of a conversation whose role is user.

    :param items: The conversation: a list of messages, or anything else.
    :param default_role: The role of an item that has none, e.g. user for Gemini's contents.
    :returns: The index, or None if there is no such item.
    """
    if not isinstance(items, list):
        return None
    for i in range(len(items) - 1, -1, -1):
        item = items[i]
        if not isinstance(item, dict):
            continue
        role = item.get("role") or default_role
        if role == USER_ROLE:
            return i
    return None


def request_segments(family: ApiFamily, body: SmarterDictType) -> list[TextSegment]:
    """
    Return the segments of the caller's latest user message, in a request of an API family.

    :param family: The API family.
    :param body: The request's JSON body.
    :returns: The segments, in document order. Empty if the latest user message has no text.
    """
    if family in (ApiFamily.OPENAI_CHAT, ApiFamily.ANTHROPIC_MESSAGES):
        messages = body.get("messages")
        index = latest_user_index(messages)
        if index is None:
            return []
        return text_parts(messages[index].get("content"), f"messages[{index}].content", CHAT_PART_TYPES)  # type: ignore[index]
    if family == ApiFamily.OPENAI_COMPLETIONS:
        return completions_prompt_segments(body.get("prompt"))
    if family == ApiFamily.OPENAI_RESPONSES:
        return responses_input_segments(body.get("input"))
    contents = body.get("contents")
    index = latest_user_index(contents, default_role=USER_ROLE)
    if index is None:
        return []
    return text_parts(contents[index].get("parts"), f"contents[{index}].parts", None)  # type: ignore[index]


def completions_prompt_segments(prompt: Any) -> list[TextSegment]:
    """
    Return the segments of a legacy Completions request's ``prompt``: a string, or a list of strings.

    :param prompt: The prompt.
    :returns: A segment for each non-empty string.
    """
    if isinstance(prompt, str):
        return text_parts(prompt, "prompt", None)
    segments: list[TextSegment] = []
    if not isinstance(prompt, list):
        return segments
    for i, item in enumerate(prompt):
        if isinstance(item, str) and item:
            segments.append(TextSegment(path=f"prompt[{i}]", text=item))
    return segments


def responses_input_segments(items: Any) -> list[TextSegment]:
    """
    Return the segments of the latest user message in the ``input`` of a Responses api request.

    :param items: The input.
    :returns: The segments.
    """
    if isinstance(items, str):
        return text_parts(items, "input", None)
    index = latest_user_index(items)
    if index is None:
        return []
    return text_parts(items[index].get("content"), f"input[{index}].content", RESPONSES_INPUT_PART_TYPES)


def response_segments(family: ApiFamily, body: SmarterDictType) -> list[TextSegment]:
    """
    Return the segments of the answer, in a whole response of an API family.

    :param family: The API family.
    :param body: The response's JSON body. A Gemini ``streamGenerateContent`` response that is not a server-sent event
        stream is a JSON array of responses: pass it as ``{"chunks": [...]}``.
    :returns: The segments, in document order.
    """
    segments: list[TextSegment] = []
    if family == ApiFamily.OPENAI_CHAT:
        for i, choice in enumerate(as_list(body.get("choices"))):
            message = as_dict(as_dict(choice).get("message"))
            segments.extend(text_parts(message.get("content"), f"choices[{i}].message.content", CHAT_PART_TYPES))
            segments.extend(text_parts(message.get("refusal"), f"choices[{i}].message.refusal", None))
    elif family == ApiFamily.OPENAI_COMPLETIONS:
        for i, choice in enumerate(as_list(body.get("choices"))):
            segments.extend(text_parts(as_dict(choice).get("text"), f"choices[{i}].text", None))
    elif family == ApiFamily.OPENAI_RESPONSES:
        segments.extend(responses_output_segments(body))
    elif family == ApiFamily.ANTHROPIC_MESSAGES:
        segments.extend(text_parts(body.get("content"), "content", CHAT_PART_TYPES))
    elif "chunks" in body:
        for k, chunk in enumerate(as_list(body.get("chunks"))):
            segments.extend(gemini_segments(as_dict(chunk), f"chunks[{k}]."))
    else:
        segments.extend(gemini_segments(body, ""))
    return segments


def responses_output_segments(body: SmarterDictType) -> list[TextSegment]:
    """
    Return the segments of a Responses api response: each message's ``output_text`` and ``refusal`` parts.

    And its ``output_text``, which some providers add, as the OpenAI SDK does.

    :param body: The response.
    :returns: The segments.
    """
    segments: list[TextSegment] = []
    for i, item in enumerate(as_list(body.get("output"))):
        for j, part in enumerate(as_list(as_dict(item).get("content"))):
            part = as_dict(part)
            path = f"output[{i}].content[{j}]"
            if part.get("type") == "refusal":
                segments.extend(text_parts(part.get("refusal"), f"{path}.refusal", None))
            else:
                segments.extend(text_parts(part.get("text"), f"{path}.text", None))
    segments.extend(text_parts(body.get("output_text"), "output_text", None))
    return segments


def gemini_segments(body: SmarterDictType, prefix: str) -> list[TextSegment]:
    """
    Return the segments of a Gemini response: the text of each candidate's parts.

    :param body: The response.
    :param prefix: The path of the response in the JSON, e.g. ``chunks[2].``, or empty.
    :returns: The segments.
    """
    segments: list[TextSegment] = []
    for c, candidate in enumerate(as_list(body.get("candidates"))):
        content = as_dict(as_dict(candidate).get("content"))
        segments.extend(text_parts(content.get("parts"), f"{prefix}candidates[{c}].content.parts", None))
    return segments


def as_list(value: Any) -> list:
    """
    Return a value if it is a list, or else an empty list.

    :param value: The value, e.g. of a key that the JSON may lack.
    :returns: The list.
    """
    if isinstance(value, list):
        return value
    return []


def as_dict(value: Any) -> SmarterDictType:
    """
    Return a value if it is a dictionary, or else an empty one.

    :param value: The value, e.g. of a key that the JSON may lack.
    :returns: The dictionary.
    """
    if isinstance(value, dict):
        return value
    return {}


###############################################################################
# Streams
###############################################################################
@dataclass
class SSEEvent:
    """
    One event of a server-sent event stream.

    :ivar raw: The event's lines, as they arrived, without the blank line that ends it.
    :ivar data: Its ``data:``, parsed as JSON, or None if it is not JSON, e.g. ``[DONE]``.
    :ivar changed: Whether :attr:`data` was changed, so that the event is written anew.
    """

    raw: str
    data: Any = None
    changed: bool = False


def parse_sse(content: bytes) -> list[SSEEvent]:
    """
    Return the events of a whole server-sent event stream.

    :param content: The stream.
    :returns: Its events, in order.
    """
    text = content.decode("utf-8", errors="replace").replace("\r\n", "\n")
    events: list[SSEEvent] = []
    for block in text.split("\n\n"):
        block = block.strip("\n")
        if not block.strip():
            continue
        data_lines = []
        for line in block.split("\n"):
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip(" "))
        data = None
        if data_lines:
            data = parse_json("\n".join(data_lines).encode())
        events.append(SSEEvent(raw=block, data=data))
    return events


def serialize_sse(events: list[SSEEvent]) -> bytes:
    """
    Return the events as a server-sent event stream: each as it arrived, or, if it changed, with its new ``data:``.

    :param events: The events.
    :returns: The stream.
    """
    blocks = []
    for event in events:
        if not event.changed:
            blocks.append(event.raw)
            continue
        lines = []
        for line in event.raw.split("\n"):
            if not line.startswith("data:"):
                lines.append(line)
        lines.append("data: " + compact_json(event.data))
        blocks.append("\n".join(lines))
    stream = "\n\n".join(blocks) + "\n\n"
    return stream.encode()


@dataclass
class StreamText:
    """
    One piece of text in one event of a stream.

    :ivar event: The index of the event.
    :ivar path: The path of the text in the event's data.
    :ivar text: The text.
    """

    event: int
    path: str
    text: str


@dataclass
class StreamSlot:
    """
    The text of one choice, content part or candidate of a streamed answer.

    :ivar deltas: The pieces that add up to its text, in order.
    :ivar copies: Its whole text, as some events repeat it, e.g. the Responses api's ``response.output_text.done``.
    """

    deltas: list[StreamText] = field(default_factory=list)
    copies: list[StreamText] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Return the slot's text: its pieces, or, if it has none, its last copy."""
        if self.deltas:
            pieces = [delta.text for delta in self.deltas]
            return "".join(pieces)
        if self.copies:
            return self.copies[-1].text
        return ""


def stream_slots(family: ApiFamily, events: list[SSEEvent]) -> dict[str, StreamSlot]:
    """
    Return the text of a streamed answer, by slot.

    :param family: The API family.
    :param events: The stream's events.
    :returns: Each slot, by a name that is unique within the stream, in the order of their first piece.
    """
    slots: dict[str, StreamSlot] = {}
    for index, event in enumerate(events):
        data = as_dict(event.data)
        for slot_name, path, text, is_copy in stream_texts(family, data):
            slot = slots.setdefault(slot_name, StreamSlot())
            piece = StreamText(event=index, path=path, text=text)
            if is_copy:
                slot.copies.append(piece)
            else:
                slot.deltas.append(piece)
    return slots


StreamTextLocation = tuple[str, str, str, bool]
"""A piece of text in an event: its slot's name, its path in the event's data, the text, and whether it is a copy."""


def stream_texts(family: ApiFamily, data: SmarterDictType) -> list[StreamTextLocation]:
    """
    Return the pieces of text in one event of a streamed answer.

    :param family: The API family.
    :param data: The event's data.
    :returns: The pieces.
    """
    if family == ApiFamily.OPENAI_CHAT:
        return openai_chat_stream_texts(data)
    if family == ApiFamily.OPENAI_COMPLETIONS:
        return openai_completions_stream_texts(data)
    if family == ApiFamily.OPENAI_RESPONSES:
        return responses_stream_texts(data)
    if family == ApiFamily.ANTHROPIC_MESSAGES:
        return anthropic_stream_texts(data)
    return gemini_stream_texts(data)


def string_at(data: SmarterDictType, *keys: str) -> Optional[str]:
    """
    Return the string at a path of nested keys.

    :param data: The outermost dictionary.
    :param keys: The keys, from the outside in.
    :returns: The string, or None if there is none.
    """
    node: Any = data
    for key in keys:
        node = as_dict(node).get(key)
    if isinstance(node, str):
        return node
    return None


def openai_chat_stream_texts(data: SmarterDictType) -> list[StreamTextLocation]:
    """
    Return the pieces of text in a Chat Completions chunk.

    They are each choice's ``delta.content`` and ``delta.refusal``.

    :param data: The event's data.
    :returns: The pieces.
    """
    pieces: list[StreamTextLocation] = []
    for i, choice in enumerate(as_list(data.get("choices"))):
        choice = as_dict(choice)
        slot = f"choice{choice.get('index', i)}"
        content = string_at(choice, "delta", "content")
        if content:
            pieces.append((slot, f"choices[{i}].delta.content", content, False))
        refusal = string_at(choice, "delta", "refusal")
        if refusal:
            pieces.append((f"{slot}:refusal", f"choices[{i}].delta.refusal", refusal, False))
    return pieces


def openai_completions_stream_texts(data: SmarterDictType) -> list[StreamTextLocation]:
    """
    Return the pieces of text in a legacy Completions chunk: each choice's ``text``.

    :param data: The event's data.
    :returns: The pieces.
    """
    pieces: list[StreamTextLocation] = []
    for i, choice in enumerate(as_list(data.get("choices"))):
        choice = as_dict(choice)
        text = string_at(choice, "text")
        if text:
            pieces.append((f"choice{choice.get('index', i)}", f"choices[{i}].text", text, False))
    return pieces


def responses_part_texts(content: Any, output_index: Any, path: str) -> list[StreamTextLocation]:
    """
    Return the copies of an output message's whole text, in a Responses api event that repeats it.

    :param content: The message's content parts.
    :param output_index: The message's index in the response's output.
    :param path: The path of the content parts in the event's data.
    :returns: A copy for each non-empty ``output_text`` or ``refusal`` part.
    """
    pieces: list[StreamTextLocation] = []
    for j, part in enumerate(as_list(content)):
        part = as_dict(part)
        text_key = "refusal" if part.get("type") == "refusal" else "text"
        text = string_at(part, text_key)
        if text:
            pieces.append((f"{output_index}:{j}", f"{path}[{j}].{text_key}", text, True))
    return pieces


def responses_stream_texts(data: SmarterDictType) -> list[StreamTextLocation]:
    """
    Return the pieces of text in a Responses api event.

    Deltas are ``response.output_text.delta`` and ``response.refusal.delta``. The events that repeat a whole text, e.g.
    ``response.output_text.done``, ``response.content_part.done``, ``response.output_item.done`` and
    ``response.completed``, are copies.

    :param data: The event's data.
    :returns: The pieces.
    """
    event_type = str(data.get("type") or "")
    slot = f"{data.get('output_index')}:{data.get('content_index')}"
    pieces: list[StreamTextLocation] = []
    delta_events = ("response.output_text.delta", "response.refusal.delta")
    copy_events = {"response.output_text.done": "text", "response.refusal.done": "refusal"}
    if event_type in delta_events:
        delta = string_at(data, "delta")
        if delta:
            pieces.append((slot, "delta", delta, False))
    elif event_type in copy_events:
        key = copy_events[event_type]
        text = string_at(data, key)
        if text:
            pieces.append((slot, key, text, True))
    elif event_type.startswith("response.content_part."):
        part = as_dict(data.get("part"))
        key = "refusal" if part.get("type") == "refusal" else "text"
        text = string_at(part, key)
        if text:
            pieces.append((slot, f"part.{key}", text, True))
    elif event_type.startswith("response.output_item."):
        item = as_dict(data.get("item"))
        pieces.extend(responses_part_texts(item.get("content"), data.get("output_index"), "item.content"))
    else:
        response = as_dict(data.get("response"))
        for i, item in enumerate(as_list(response.get("output"))):
            content = as_dict(item).get("content")
            pieces.extend(responses_part_texts(content, i, f"response.output[{i}].content"))
    return pieces


def anthropic_stream_texts(data: SmarterDictType) -> list[StreamTextLocation]:
    """
    Return the pieces of text in an Anthropic Messages event.

    They are the texts of ``content_block_delta`` and ``content_block_start`` events.

    :param data: The event's data.
    :returns: The pieces.
    """
    event_type = data.get("type")
    slot = str(data.get("index"))
    pieces: list[StreamTextLocation] = []
    if event_type == "content_block_delta":
        if string_at(data, "delta", "type") == "text_delta":
            text = string_at(data, "delta", "text")
            if text:
                pieces.append((slot, "delta.text", text, False))
    elif event_type == "content_block_start":
        text = string_at(data, "content_block", "text")
        if text:
            pieces.append((slot, "content_block.text", text, False))
    return pieces


def gemini_stream_texts(data: SmarterDictType) -> list[StreamTextLocation]:
    """
    Return the pieces of text in a chunk of a Gemini stream, which has the form of a whole response.

    :param data: The chunk.
    :returns: The text of each candidate's parts.
    """
    pieces: list[StreamTextLocation] = []
    for c, candidate in enumerate(as_list(data.get("candidates"))):
        candidate = as_dict(candidate)
        slot = f"candidate{candidate.get('index', c)}"
        parts = as_list(as_dict(candidate.get("content")).get("parts"))
        for p, part in enumerate(parts):
            text = string_at(as_dict(part), "text")
            if text:
                pieces.append((slot, f"candidates[{c}].content.parts[{p}].text", text, False))
    return pieces


###############################################################################
# Errors
###############################################################################
def vendor_error(family: Optional[ApiFamily], message: str) -> SmarterDictType:
    """
    Return the body of an error response, in the API family's own format, for what a guardrail blocked.

    The family's SDKs raise it as a ``400 Bad Request``, like any request that the provider refuses.

    :param family: The API family, or None for OpenAI's format, which the Proxy's other errors use.
    :param message: The guardrail's message.
    :returns: The body.
    """
    if family == ApiFamily.ANTHROPIC_MESSAGES:
        return {"type": "error", "error": {"type": "invalid_request_error", "message": message}}
    if family == ApiFamily.GEMINI:
        return {"error": {"code": 400, "message": message, "status": "INVALID_ARGUMENT"}}
    return {
        "error": {
            "message": message,
            "type": "invalid_request_error",
            "param": None,
            "code": GUARDRAIL_ERROR_CODE,
        }
    }


__all__ = [
    "ApiFamily",
    "GUARDRAIL_ERROR_CODE",
    "SSEEvent",
    "StreamSlot",
    "StreamText",
    "api_family",
    "compact_json",
    "parse_json",
    "parse_sse",
    "request_segments",
    "response_segments",
    "serialize_sse",
    "stream_slots",
    "text_parts",
    "vendor_error",
]
