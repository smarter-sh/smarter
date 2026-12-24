"""A prompt's progress events, and the sink that the prompt running in a context sends them to."""

import contextvars
from contextlib import contextmanager
from typing import Any, Callable, Generator, Optional

from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


ProgressSink = Callable[[SmarterDictType], None]
_progress_sink: contextvars.ContextVar[Optional[ProgressSink]] = contextvars.ContextVar(
    "smarter_prompt_progress_sink", default=None
)


class PromptProgressEvents:
    """The ``type`` of each progress event."""

    LLM_REQUEST = "llm_request"
    TOOL_REQUESTED = "tool_requested"
    TOOL_RESPONDED = "tool_responded"
    PLUGIN_CALLED = "plugin_called"
    MCP_TOOL_CALLED = "mcp_tool_called"
    MCP_TOOL_RESPONDED = "mcp_tool_responded"
    MCP_TOOL_FAILED = "mcp_tool_failed"


@contextmanager
def progress_sink(sink: ProgressSink) -> Generator[None, None, None]:
    """
    Send the progress events of the prompt that runs in this context to ``sink``.

    :param sink: Called with each progress event, a JSON-serializable dict.
    :type sink: ProgressSink
    """
    token = _progress_sink.set(sink)
    try:
        yield
    finally:
        _progress_sink.reset(token)


def emit(event_type: str, message: str, **detail: Any) -> None:
    """
    Send a progress event to the current prompt's sink, if it has one.

    A prompt without a streaming client has no sink, so this does nothing. A failing sink is
    logged, and never fails the prompt.

    :param event_type: One of :class:`PromptProgressEvents`.
    :type event_type: str
    :param message: A short, human-readable description of the step.
    :type message: str
    :param detail: Other JSON-serializable fields of the event.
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
