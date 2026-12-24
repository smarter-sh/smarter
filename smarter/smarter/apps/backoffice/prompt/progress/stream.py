"""The prompt api's response as Server-Sent Events."""

import asyncio
import json as std_json  # one-line JSON: smarter.lib.json.dumps always indents
from http import HTTPStatus
from typing import AsyncIterator, Callable, Optional

from asgiref.sync import sync_to_async
from django.http import HttpRequest, HttpResponse, StreamingHttpResponse
from pydantic import JsonValue

from smarter.lib import logging
from smarter.lib.django.connections import close_thread_connections
from smarter.lib.logging.redis_log_handler import bind_log_context
from smarter.lib.typing import SmarterDictType

from .events import progress_sink
from .executor import prompt_executor

logger = logging.getSmarterLogger(__name__)


EVENT_STREAM_CONTENT_TYPE = "text/event-stream"
KEEPALIVE_SECONDS = 15.0


def wants_event_stream(request: HttpRequest) -> bool:
    """
    True if the client asked for the prompt api's response as Server-Sent Events.

    :param request: The prompt api's request.
    :type request: django.http.HttpRequest
    :returns: True if the request's Accept header includes ``text/event-stream``.
    :rtype: bool
    """
    return EVENT_STREAM_CONTENT_TYPE in request.META.get("HTTP_ACCEPT", "")


def _sse(event: Optional[str], data: JsonValue) -> str:
    """One SSE frame.

    Its JSON data has no newlines, so it fits on one ``data:`` line.
    """
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {std_json.dumps(data, default=str)}\n\n"


def _response_json(response: HttpResponse) -> JsonValue:
    """The JSON content of the prompt api's response, or its text if it isn't JSON."""
    content = response.content.decode(response.charset or "utf-8")
    try:
        return std_json.loads(content)
    except ValueError:
        return {"error": content}


async def prompt_event_stream(
    complete: Callable[[], HttpResponse], on_error: Callable[[Exception], HttpResponse]
) -> AsyncIterator[str]:
    """
    Run a prompt in a thread of :func:`prompt_executor`, and yield its progress, then its result, as SSE frames.

    :param complete: Runs the prompt synchronously, and returns the prompt api's JSON response.
    :type complete: Callable[[], django.http.HttpResponse]
    :param on_error: Returns the prompt api's JSON error response for an exception that
        ``complete`` raised.
    :type on_error: Callable[[Exception], django.http.HttpResponse]
    :yields: SSE frames: progress events and keepalives, then the result.
    :rtype: AsyncIterator[str]
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[SmarterDictType] = asyncio.Queue()

    def sink(event: SmarterDictType) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def run() -> HttpResponse:
        try:
            with progress_sink(sink):
                try:
                    return complete()
                # pylint: disable=broad-exception-caught
                except Exception as e:
                    logger.exception("the prompt failed.")
                    return on_error(e)
        finally:
            # the worker thread's database connection is its own.
            close_thread_connections()

    yield "retry: 3000\n\n"
    task = asyncio.ensure_future(sync_to_async(run, thread_sensitive=False, executor=prompt_executor())())
    try:
        while not task.done() or not queue.empty():
            getter = asyncio.ensure_future(queue.get())
            done, _ = await asyncio.wait({getter, task}, timeout=KEEPALIVE_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                yield _sse("progress", getter.result())
                continue
            getter.cancel()
            if not done:
                yield ": keepalive\n\n"
        response = task.result()
        yield _sse("result", {"status": response.status_code, "response": _response_json(response)})
    finally:
        # a client that disconnects doesn't stop the prompt, which finishes in its thread,
        # and is saved in the chat session's history.
        if not task.done():
            logger.info(
                "the client disconnected before the prompt finished.",
            )


def prompt_event_stream_response(
    complete: Callable[[], HttpResponse], on_error: Callable[[Exception], HttpResponse]
) -> StreamingHttpResponse:
    """
    The prompt api's response as Server-Sent Events.

    See :func:`prompt_event_stream`. ``complete`` and ``on_error`` run in the request's log
    context, so that the prompt's log records reach the user's server log stream, tagged with the
    request's id. See :func:`smarter.lib.logging.redis_log_handler.bind_log_context`.

    :param complete: Runs the prompt synchronously, and returns the prompt api's JSON response.
    :type complete: Callable[[], django.http.HttpResponse]
    :param on_error: Returns the prompt api's JSON error response for an exception that
        ``complete`` raised.
    :type on_error: Callable[[Exception], django.http.HttpResponse]
    :returns: A streaming ``text/event-stream`` response, whose http status is always 200. The
        prompt's own status is in its ``result`` event.
    :rtype: django.http.StreamingHttpResponse
    """
    # the prompt runs while the response streams, after the request's log context is reset.
    response = StreamingHttpResponse(
        prompt_event_stream(bind_log_context(complete), bind_log_context(on_error)),
        content_type=EVENT_STREAM_CONTENT_TYPE,
        status=HTTPStatus.OK.value,
    )
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


__all__ = [
    "EVENT_STREAM_CONTENT_TYPE",
    "KEEPALIVE_SECONDS",
    "prompt_event_stream",
    "prompt_event_stream_response",
    "wants_event_stream",
]
