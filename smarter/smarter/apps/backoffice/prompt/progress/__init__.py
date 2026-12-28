"""
Interim progress of a prompt, for clients that stream the prompt api's response.

A prompt can take a while: the LLM may call tools, plugins and MCP servers, and each tool call adds another round trip
to the LLM. A client that sends ``Accept: text/event-stream`` to a LLMClient's prompt api receives Server-Sent Events
(SSE) while the prompt runs, followed by the same JSON that a non-streaming client receives. See
:class:`smarter.apps.frontoffice.llmclient.api.v1.views.base.LLMClientApiBaseViewSet`.

The prompt itself runs synchronously, exactly as it does for a non-streaming client, in a thread of the prompts' own
pool, :func:`prompt_executor`. Its progress comes from the signals that the prompt already sends (``chat_request``,
``llm_tool_requested``, ``chat_plugin_called``, ``mcpclient_tool_called``, ...). The receivers of
:mod:`~smarter.apps.backoffice.prompt.progress.receivers` forward them to the sink of the prompt that sent them, which
is held in a :class:`contextvars.ContextVar`, so that concurrent prompts never see each other's events.

SSE payload format ------------------

- ``retry: 3000`` is sent once, first.
- ``event: progress`` with ``data: {"type": ..., "message": ..., ...}`` for each step.
- ``: keepalive`` comments while the prompt is idle, e.g. waiting on the LLM.
- ``event: result`` with ``data: {"status": <http status>, "response": <the api's json>}``, last.

The package's modules:

- :mod:`~smarter.apps.backoffice.prompt.progress.events`: :class:`PromptProgressEvents`, :func:`progress_sink` and
  :func:`emit`.
- :mod:`~smarter.apps.backoffice.prompt.progress.receivers`: the signals' receivers, which the package imports, so that
  the app connects them when it is ready.
- :mod:`~smarter.apps.backoffice.prompt.progress.executor`: :func:`prompt_executor`.
- :mod:`~smarter.apps.backoffice.prompt.progress.stream`: :func:`wants_event_stream` and
  :func:`prompt_event_stream_response`.
"""

from . import receivers  # noqa: F401  # connects the signals' receivers
from .events import (
    PromptProgressEvents,
    emit,
    progress_sink,
)
from .executor import (
    PROMPT_THREAD_NAME_PREFIX,
    prompt_executor,
)
from .stream import (
    prompt_event_stream,
    prompt_event_stream_response,
    wants_event_stream,
)

__all__ = [
    "PROMPT_THREAD_NAME_PREFIX",
    "PromptProgressEvents",
    "emit",
    "progress_sink",
    "prompt_event_stream",
    "prompt_event_stream_response",
    "prompt_executor",
    "wants_event_stream",
]
