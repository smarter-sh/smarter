"""Test the streams of Server-Sent Events, through the real Redis."""

import asyncio
import uuid
from contextlib import aclosing
from http import HTTPStatus
from unittest.mock import PropertyMock, patch

from redis.exceptions import ConnectionError as RedisConnectionError

from smarter.lib.cache import broadcast
from smarter.lib.django.http import event_stream
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestEventStreams(SmarterTestBase):
    """Test :mod:`smarter.lib.django.http.event_stream`."""

    def setUp(self):
        super().setUp()
        self.streams = event_stream.EventStreams(f"smarter:test:{uuid.uuid4().hex}:")
        # the real one would install signal handlers in the test process.
        patcher = patch.object(event_stream, "watch_for_shutdown")
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, *messages: str, limit: int) -> list[str]:
        """Open a stream, send it messages once it is ready, and return its first frames."""

        async def collect() -> list[str]:
            frames = []
            async with aclosing(self.streams.frames("1")) as stream:
                async for frame in stream:
                    frames.append(frame)
                    if frame == event_stream.READY:
                        for message in messages:
                            await asyncio.to_thread(self.streams.publish, "1", message)
                    if len(frames) >= limit:
                        break
            return frames

        return asyncio.run(collect())

    def test_events_arrive_in_order(self):
        frames = self.read('{"a": 1}', '{"a": 2}', limit=4)
        self.assertEqual(frames, [event_stream.RETRY, event_stream.READY, 'data: {"a": 1}\n\n', 'data: {"a": 2}\n\n'])

    def test_a_quiet_stream_is_kept_open(self):
        with patch.object(event_stream, "WAIT_SECONDS", 0.05):
            frames = self.read(limit=3)
        self.assertEqual(frames[2], event_stream.KEEPALIVE)

    def test_it_ends_by_itself(self):
        """After its time, so that the session is checked again, and when the server stops."""
        with patch.object(event_stream, "STREAM_SECONDS", 0):
            self.assertEqual(self.read(limit=9), [event_stream.RETRY, event_stream.READY])
        with patch.object(event_stream, "is_shutting_down", return_value=True):
            self.assertEqual(self.read(limit=9), [event_stream.RETRY, event_stream.READY])

    def test_without_redis_the_browser_tries_later(self):
        with patch.object(broadcast.PubSub, "psubscribe", side_effect=RedisConnectionError("down")):
            self.assertEqual(self.read(limit=9), [event_stream.RETRY_LATER])

    def test_the_response(self):
        response = self.streams.response("1")
        self.assertEqual(response["Content-Type"], "text/event-stream")
        self.assertEqual(response["Cache-Control"], "no-cache")
        self.assertEqual(response["X-Accel-Buffering"], "no")

    def test_too_many_streams(self):
        full = PropertyMock(return_value=event_stream.MAXIMUM_STREAMS)
        with patch.object(broadcast.Broadcast, "count", full):
            self.assertEqual(self.streams.response("1").status_code, HTTPStatus.SERVICE_UNAVAILABLE)
