"""
The cache of the results of LLM tool calls.

A tool call is executed by an MCP server, an Extension, or the public tools of the platform's own MCPServer. All of them
cache their results with :func:`cached_tool_call`, so that an identical call, from any LLMClient or conversation, is
answered without executing the tool again:

.. code-block:: python

    result = cached_tool_call(
        namespace="mcpclient",
        key=(mcpclient.pk, mcpclient.fingerprint, "tool", "search"),
        arguments={"query": "dns"},
        timeout=3600,
        call=run,
    )
    result.value   # the tool's result
    result.cached  # True if it was read from the cache

**Rules**

- The cache key consists of the namespace, the key and the call's arguments. The key must therefore include everything
  else that can affect the result.
- Results are JSON, so that they can be stored and shared.
- Errors are never cached, whether the call raises them or returns them.
- With a timeout of 0 or less, the tool is always executed.

The caller decides what may be cached. A tool that modifies data, or whose result depends on the user, must be called
with a timeout of 0.
"""

from dataclasses import dataclass
from typing import Callable, Union

from cache_results import cache_results
from pydantic import BaseModel, JsonValue

from smarter.lib import json, logging

logger = logging.getSmarterLogger(__name__)

ERROR_TEXT_PREFIX = "Error:"
"""The prefix that identifies a text result as an error, e.g. in the result of an MCP tool."""

ERROR_KEY = "error"
"""The key that identifies a JSON object as an error, e.g. in the result of an Extension's tool."""

ToolCall = Callable[[], JsonValue]
"""
A function without parameters that executes a tool call, and returns the result as JSON.

It reports an error by raising an exception, or by returning a result that the ``is_error`` function of
:func:`cached_tool_call` recognizes.
"""

ToolCallErrorCheck = Callable[[JsonValue], bool]
"""A function that returns whether the result of a tool call is an error, e.g. :func:`is_error_result`."""

ToolCallKeyPart = Union[str, int, float, bool, None]
"""The type of each element of a tool call's key, e.g. an id, a version or the name of a tool."""


@dataclass(frozen=True)
class CachedToolResult:
    """
    The result of a tool call, and its origin.

    :param value: The result.
    :param cached: True if the result was read from the cache, and False if the tool was executed.
    """

    value: JsonValue
    cached: bool


class _ErrorResult(Exception):
    """
    Raised when a tool returns an error, to prevent the error from being cached.

    ``@cache_results`` stores every value that a function returns, but nothing if the function raises an exception. The
    caller catches this exception, and returns its value as an ordinary result.
    """

    def __init__(self, value: JsonValue):
        """
        Initialize the exception.

        :param value: The tool's result, which the caller returns without caching it.
        """
        super().__init__("the tool returned an error")
        self.value = value


def is_error_result(value: JsonValue) -> bool:
    """
    Return whether the result of a tool call is an error, according to the conventions of Smarter's tools.

    :param value: The result.
    :returns: True for text that starts with :data:`ERROR_TEXT_PREFIX`, and for a JSON object that contains
        :data:`ERROR_KEY`, including one that is serialized as text.
    """
    if isinstance(value, dict):
        return ERROR_KEY in value
    if isinstance(value, str):
        text = value.lstrip()
        if text.startswith(ERROR_TEXT_PREFIX):
            return True
        if text.startswith("{") and f'"{ERROR_KEY}"' in text:
            try:
                parsed = json.loads(text)
            except ValueError:
                return False
            if not isinstance(parsed, dict):
                return False
            return ERROR_KEY in parsed
    return False


def canonical_arguments(arguments: Union[BaseModel, JsonValue]) -> str:
    """
    Serialize the arguments of a tool call for the cache key, so that equal arguments always produce the same text.

    :param arguments: The arguments, as a validated Pydantic model or as JSON.
    :returns: The arguments as JSON text. The keys of a JSON object are sorted. Those of a model are in the order of its
        fields.
    """
    if isinstance(arguments, BaseModel):
        return arguments.model_dump_json()
    return json.dumps(arguments, sort_keys=True, default=str)


def cached_tool_call(
    namespace: str,
    key: tuple[ToolCallKeyPart, ...],
    arguments: Union[BaseModel, JsonValue],
    timeout: int,
    call: ToolCall,
    is_error: ToolCallErrorCheck = is_error_result,
) -> CachedToolResult:
    """
    Return the result of a tool call from the cache, or execute the call and cache its result.

    :param namespace: The type of tool, e.g. ``mcpclient``, which separates the keys of different types.
    :param key: The values that identify the tool, and everything else that can affect its result, e.g. the id and
        fingerprint of an MCPClient and the name of the tool.
    :param arguments: The arguments of the call.
    :param timeout: The time to cache the result, in seconds. With 0 or less, the cache is not used.
    :param call: Executes the tool call. It is called only if the result isn't cached.
    :param is_error: Returns whether a result is an error. An error is returned to the caller but not cached.
    :returns: The result, and whether it was read from the cache.
    :raises Exception: Any exception that ``call`` raises.
    """
    if timeout <= 0:
        return CachedToolResult(value=call(), cached=False)
    executed = False

    # pylint: disable=W0613
    @cache_results(timeout=timeout)
    def get_cached_tool_call_result(namespace: str, key: tuple, arguments: str) -> JsonValue:
        """
        Execute the tool call.

        The result is cached, by the function's parameters.

        :param namespace: The namespace of the kind of tool.
        :param key: The identity of the tool, and everything else that can change its result.
        :param arguments: The arguments, as canonical JSON.
        :returns: The result.
        :raises _ErrorResult: If the result is an error, so that it isn't cached.
        """
        nonlocal executed
        executed = True
        logger.debug(
            "cache miss, running the tool. namespace=%s key=%s arguments=%s",
            namespace,
            key,
            arguments,
        )
        value = call()

        if is_error(value):
            # raise instead of return, so that @cache_results doesn't store the error.
            raise _ErrorResult(value)
        return value

    try:
        value = get_cached_tool_call_result(namespace, key, canonical_arguments(arguments))
    except _ErrorResult as error:
        return CachedToolResult(value=error.value, cached=False)
    return CachedToolResult(value=value, cached=not executed)


__all__ = [
    "ERROR_KEY",
    "ERROR_TEXT_PREFIX",
    "CachedToolResult",
    "ToolCall",
    "ToolCallErrorCheck",
    "ToolCallKeyPart",
    "cached_tool_call",
    "canonical_arguments",
    "is_error_result",
]
