"""
Stream events to web browsers in real time, using Server-Sent Events (SSE).

An :class:`EventStreams` instance represents a family of streams, such as those of App Builder's projects, in which each
stream is identified by a topic. Any process, including a Celery worker, can publish an event to a topic. A view authorizes
the request and returns a streaming response, which delivers the topic's events to an ``EventSource`` in the browser::

    project_events = EventStreams("smarter:appbuilder:events:")

    # in any process
    project_events.publish(str(project.pk), event.model_dump_json())

    # in a view, after authorizing the request
    return project_events.response(str(project.pk))

**Authorization.** This module performs no access control. The view must verify that the user is permitted to read the topic
before it returns the response. Each stream closes after :data:`STREAM_SECONDS`, and the browser reconnects automatically,
so the view's authorization check is repeated at that interval.

**Delivery.** Events are notifications, not a durable record: those published while a browser is disconnected are lost. Each
stream therefore begins with an event named ``ready``, on which the page should reload its state.

**Transport.** Events travel between processes through Redis. See :mod:`smarter.lib.cache.broadcast`.
"""

import time
from collections.abc import AsyncGenerator, AsyncIterator
from http import HTTPStatus
from typing import Union

from asgiref.sync import sync_to_async
from django.db import connections
from django.http import HttpResponse, StreamingHttpResponse

from smarter.lib import logging
from smarter.lib.cache.broadcast import Broadcast, BroadcastUnavailableError, publish

from .shutdown import is_shutting_down, watch_for_shutdown

logger = logging.getSmarterLogger(__name__)

STREAM_SECONDS = 300
"""The maximum duration of a stream, in seconds, after which the browser reconnects and is authorized again."""

WAIT_SECONDS = 5.0
"""The maximum time to wait for an event, in seconds, before sending a keepalive comment.

Keepalives prevent proxies from closing an idle connection. The stream also checks for a server shutdown at this interval,
which must therefore be shorter than uvicorn's graceful shutdown timeout.
"""

MAXIMUM_STREAMS = 50
"""The maximum number of concurrent streams per family in each web server process.

Every open stream counts toward uvicorn's connection limit, which is the Helm chart's ``limitConcurrency`` (100 by default).
This maximum reserves half of that capacity for other requests. A client that is refused should fall back to polling.
"""

RETRY = "retry: 3000\n\n"
"""The SSE field that sets the browser's reconnection delay to 3 seconds."""

RETRY_LATER = "retry: 30000\n\n"
"""The SSE field that sets the reconnection delay to 30 seconds, sent when Redis is unavailable."""

READY = "event: ready\ndata: {}\n\n"
"""The event that confirms that the subscription is active, so that subsequent events will be delivered."""

KEEPALIVE = ": keepalive\n\n"
"""
A comment in the Server-Sent Events format, which browsers ignore.

It is sent while there are no events, so that proxies don't close an idle connection.
"""


def event_stream_response(frames: AsyncIterator[str]) -> StreamingHttpResponse:
    """
    Build a Server-Sent Events response, with caching and proxy buffering disabled.

    :param frames: An asynchronous iterator of SSE frames, each terminated by a blank line.
    :returns: The streaming response.
    """
    response = StreamingHttpResponse(frames, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


class EventStreams:
    """
    A family of event streams, each identified by a topic.

    Create each instance once, at module level, so that all of its streams share a single Redis subscription.

    :param prefix: The prefix of the family's Redis channel names, e.g. ``smarter:appbuilder:events:``.
    """

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        self.broadcast = Broadcast(prefix)

    def publish(self, topic: str, data: str) -> bool:
        """
        Publish an event to a topic.

        Redis errors are logged and suppressed.

        :param topic: The topic, e.g. a project's id.
        :param data: The event, serialized as single-line JSON. It must not contain information that the topic's
            subscribers are not authorized to see.
        :returns: True if Redis accepted the event, regardless of whether the topic has any subscribers.
        """
        return publish(f"{self.prefix}{topic}", data)

    def response(self, topic: str) -> Union[StreamingHttpResponse, HttpResponse]:
        """
        Return a response that streams a topic's events.

        :param topic: The topic. The caller is responsible for verifying that the user may read it.
        :returns: The streaming response, or ``503 Service Unavailable`` if this process already has
            :data:`MAXIMUM_STREAMS` open streams.
        """
        if self.broadcast.count >= MAXIMUM_STREAMS:
            logger.warning("refused a stream of %s: %s are open.", self.prefix, MAXIMUM_STREAMS)
            return HttpResponse(status=HTTPStatus.SERVICE_UNAVAILABLE)
        return event_stream_response(self.frames(topic))

    async def frames(self, topic: str) -> AsyncGenerator[str]:
        """
        Generate the SSE frames of a topic.

        :param topic: The topic.
        :yields: The reconnection delay and the ``ready`` event, followed by each event as it is published, with
            keepalive comments while the topic is idle. If Redis is unavailable, only a longer reconnection delay.
        """
        watch_for_shutdown()
        # close the view's database connections, which would otherwise remain open for the duration of the stream.
        await sync_to_async(connections.close_all)()
        deadline = time.monotonic() + STREAM_SECONDS
        try:
            async with self.broadcast.listen(f"{self.prefix}{topic}") as listener:
                yield RETRY
                yield READY
                while time.monotonic() < deadline and not is_shutting_down():
                    message = await listener.next(WAIT_SECONDS)
                    if listener.is_ended:
                        return
                    if message is None:
                        yield KEEPALIVE
                    else:
                        yield f"data: {message}\n\n"
        except BroadcastUnavailableError:
            yield RETRY_LATER


__all__ = ["MAXIMUM_STREAMS", "STREAM_SECONDS", "EventStreams", "event_stream_response"]
