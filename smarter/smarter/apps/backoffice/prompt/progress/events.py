"""
A prompt's progress events, and the sink that receives them.

A streamed prompt runs inside :func:`progress_sink`, and anything that runs in its context reports a step with
:func:`emit`. The sink is held in a :class:`contextvars.ContextVar`, so concurrent prompts never receive each other's
events.
"""

import contextvars
from contextlib import contextmanager
from typing import Any, Callable, Generator, Optional

from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


ProgressSink = Callable[[SmarterDictType], None]
"""A function that receives each progress event of a prompt, a dictionary that can be serialized as JSON."""

_progress_sink: contextvars.ContextVar[Optional[ProgressSink]] = contextvars.ContextVar(
    "smarter_prompt_progress_sink", default=None
)
"""The sink of the prompt that runs in this context, or None if its client doesn't stream."""


class PromptProgressEvents:
    """The value of a progress event's ``type``, which tells the client what step the prompt has reached."""

    LLM_REQUEST = "llm_request"
    """The prompt, or the results of its tool calls, were sent to the LLM."""

    TOOL_REQUESTED = "tool_requested"
    """The LLM called a tool."""

    TOOL_RESPONDED = "tool_responded"
    """A tool returned its result."""

    PLUGIN_CALLED = "plugin_called"
    """A plugin is answering a tool call."""

    MCP_TOOL_CALLED = "mcp_tool_called"
    """A tool of an MCP server was called."""

    MCP_TOOL_RESPONDED = "mcp_tool_responded"
    """A tool of an MCP server returned its result, which may be an error."""

    MCP_TOOL_FAILED = "mcp_tool_failed"
    """A tool of an MCP server could not be called."""


@contextmanager
def progress_sink(sink: ProgressSink) -> Generator[None, None, None]:
    """
    Send the progress events of the prompt that runs in this context to a sink, for the length of the block.

    .. code-block:: python

        with progress_sink(events.append):
            emit(PromptProgressEvents.LLM_REQUEST, "Sending the prompt to the LLM")

    :param sink: Called with each progress event.
    :returns: A context manager, whose value is None.
    """
    token = _progress_sink.set(sink)
    try:
        yield
    finally:
        _progress_sink.reset(token)


def emit(event_type: str, message: str, **detail: Any) -> None:
    """
    Send a progress event to the current prompt's sink, if it has one.

    A prompt without a streaming client has no sink, so this does nothing. A failing sink is logged, and never fails the
    prompt.

    :param event_type: One of :class:`PromptProgressEvents`.
    :param message: A short description of the step, which the chat shows to the person.
    :param detail: Other fields of the event, which can be serialized as JSON.
    """
    sink = _progress_sink.get()
    if sink is None:
        return
    try:
        sink({"type": event_type, "message": message, **detail})
    # pylint: disable=broad-exception-caught
    except Exception:
        logger.exception("failed to send a progress event.")


__all__ = [
    "ProgressSink",
    "PromptProgressEvents",
    "emit",
    "progress_sink",
]
