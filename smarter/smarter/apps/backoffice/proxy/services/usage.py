"""
Read the token usage that a provider reports in its response.

:func:`response_usage` reads a whole response, and :class:`SSEUsageReader` a server-sent event stream as it passes
through. Both understand the usage of the OpenAI, Anthropic, Google Gemini and Cohere APIs: see :func:`extract_usage`.
"""

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from smarter.lib import json
from smarter.lib.typing import SmarterDictType

MAX_SSE_LINE = 1024 * 1024
"""The most bytes of a server-sent event line that is read for token usage.

Longer lines are skipped.
"""


@dataclass
class Usage:
    """
    The tokens of one request, as the provider reports them.

    It is false when it has no tokens. Two are equal when their tokens are, whatever the model.
    """

    prompt_tokens: int = 0
    """The tokens of the prompt, those read from or written to a prompt cache included."""

    completion_tokens: int = 0
    """The tokens of the answer."""

    total_tokens: int = 0
    """All tokens, as the provider reports them, or else the sum of the two."""

    model: Optional[str] = field(default=None, compare=False)
    """The model that answered, by which the tokens are priced, or None."""

    def merge(self, other: Optional["Usage"]) -> "Usage":
        """
        Combine the usage of two events of one stream.

        Providers report cumulative counts: e.g. Anthropic's ``message_start`` has the input tokens and
        ``message_delta`` the output tokens, and Gemini repeats its usage in every chunk. The larger of each count is
        therefore kept.

        :param other: The usage of the other event, or None.
        :returns: The combined usage.
        """
        if other is None:
            return self
        prompt = max(self.prompt_tokens, other.prompt_tokens)
        completion = max(self.completion_tokens, other.completion_tokens)
        return Usage(
            prompt,
            completion,
            max(self.total_tokens, other.total_tokens, prompt + completion),
            self.model or other.model,
        )

    def __bool__(self) -> bool:
        """
        Return whether the provider reported any tokens.

        :returns: True if a count is not zero.
        """
        return bool(self.prompt_tokens or self.completion_tokens or self.total_tokens)

    def as_dict(self) -> SmarterDictType:
        """
        Return the usage, as the journal records it.

        :returns: The token counts, and the model that answered.
        """
        retval: SmarterDictType = {
            "promptTokens": self.prompt_tokens,
            "completionTokens": self.completion_tokens,
            "totalTokens": self.total_tokens,
            "model": self.model,
        }
        return retval


def _int(data: Mapping, *keys: str) -> int:
    """
    Return the sum of the integers at some keys, without those that are missing or not integers.

    :param data: The mapping.
    :param keys: The keys.
    :returns: The sum.
    """
    total = 0
    for key in keys:
        value = data.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            total += value
    return total


def _usage(data: Any) -> Optional[Usage]:
    """
    Return the usage in a provider's usage object: OpenAI's, Anthropic's, or Cohere's.

    :param data: The object.
    :returns: The usage, or None if it has no tokens.
    """
    if not isinstance(data, dict):
        return None
    for nested in ("billed_units", "tokens"):
        # Cohere: {"billed_units": {"input_tokens": ..., "output_tokens": ...}}
        if isinstance(data.get(nested), dict):
            return _usage(data[nested])
    prompt = _int(data, "prompt_tokens", "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    completion = _int(data, "completion_tokens", "output_tokens")
    total = _int(data, "total_tokens") or prompt + completion
    usage = Usage(prompt, completion, total)
    return usage if usage else None


def extract_usage(data: Any) -> Optional[Usage]:
    """
    Return the token usage of a response body, or of one event of a stream, as the provider reports it.

    - OpenAI, and OpenAI-compatible APIs: ``usage.prompt_tokens`` and ``usage.completion_tokens``, or, for the Responses
      API, ``usage.input_tokens`` and ``usage.output_tokens``, also in ``response.usage``.
    - Anthropic: ``usage.input_tokens`` and ``usage.output_tokens``, also in ``message.usage`` of a stream's
      ``message_start`` event.
    - Google Gemini: ``usageMetadata.promptTokenCount`` and ``usageMetadata.candidatesTokenCount``, with its
      ``thoughtsTokenCount``.
    - Cohere: ``meta.billed_units`` (v1), or ``usage.billed_units`` (v2).

    :param data: The parsed JSON.
    :returns: The usage, or None if the body reports none.
    """
    if not isinstance(data, dict):
        return None
    usage = Usage()
    for parent, key in (("", "usage"), ("message", "usage"), ("response", "usage"), ("meta", "billed_units")):
        container = data.get(parent) if parent else data
        if isinstance(container, dict):
            usage = usage.merge(_usage(container.get(key)))
    gemini = data.get("usageMetadata")
    if isinstance(gemini, dict):
        prompt = _int(gemini, "promptTokenCount")
        completion = _int(gemini, "candidatesTokenCount", "thoughtsTokenCount")
        total = _int(gemini, "totalTokenCount") or prompt + completion
        usage = usage.merge(Usage(prompt, completion, total))
    if usage:
        # the model that answered, to price the tokens. Gemini reports it as modelVersion.
        for container in (data, data.get("message"), data.get("response")):
            if isinstance(container, dict) and isinstance(container.get("model"), str):
                usage.model = container["model"]
                break
        else:
            if isinstance(data.get("modelVersion"), str):
                usage.model = data["modelVersion"]
    return usage if usage else None


class SSEUsageReader:
    """
    Reads the token usage of a server-sent event stream as it passes through, from its ``data:`` lines.

    .. code-block:: python

        reader = SSEUsageReader()
        for chunk in chunks:
            reader.feed(chunk)
        reader.close()
        usage = reader.usage
    """

    def __init__(self):
        """Initialize a reader that has read nothing."""
        self.usage = Usage()
        self._buffer = b""

    def feed(self, chunk: bytes) -> None:
        """
        Read the complete lines of a chunk, and keep the rest for the next one.

        :param chunk: The next bytes of the stream.
        """
        self._buffer += chunk
        *lines, self._buffer = self._buffer.split(b"\n")
        if len(self._buffer) > MAX_SSE_LINE:
            self._buffer = b""
        for line in lines:
            self._read_line(line)

    def close(self) -> None:
        """Read the last line, if the stream did not end with a line break."""
        self._read_line(self._buffer)
        self._buffer = b""

    def _read_line(self, line: bytes) -> None:
        """
        Add the usage of one line, if it is a ``data:`` line whose JSON reports any.

        :param line: The line.
        """
        line = line.strip()
        if not line.startswith(b"data:"):
            return
        payload = line[5:].strip()
        if not payload or payload == b"[DONE]":
            return
        try:
            self.usage = self.usage.merge(extract_usage(json.loads(payload)))
        except (ValueError, TypeError):
            return


def response_usage(content: bytes, content_type: str) -> Optional[Usage]:
    """
    Return the token usage of a whole response: a JSON body, or a whole server-sent event stream.

    :param content: The body.
    :param content_type: Its content type.
    :returns: The usage, or None if it reports none.
    """
    if content_type.startswith("text/event-stream"):
        reader = SSEUsageReader()
        reader.feed(content)
        reader.close()
        return reader.usage or None
    if "json" not in content_type:
        return None
    try:
        usage = extract_usage(json.loads(content))
    except (ValueError, TypeError):
        usage = None
    return usage


__all__ = ["MAX_SSE_LINE", "SSEUsageReader", "Usage", "extract_usage", "response_usage"]
