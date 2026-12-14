"""Test :mod:`smarter.lib.django.http.streaming`."""

from typing import Iterator

from asgiref.sync import async_to_sync

from smarter.lib.django.http.streaming import stream_asynchronously
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestStreamAsynchronously(SmarterTestBase):
    """Test :func:`smarter.lib.django.http.streaming.stream_asynchronously`."""

    def setUp(self):
        super().setUp()
        self.closed: list[bool] = []

    def chunks(self) -> Iterator[bytes]:
        """A synchronous stream that records when it is closed."""
        try:
            yield b"data: 1\n\n"
            yield b"data: 2\n\n"
        finally:
            self.closed.append(True)

    def test_whole_stream(self):
        """Every chunk is passed on, in order, and the stream is closed."""

        async def read_all() -> list[bytes]:
            return [chunk async for chunk in stream_asynchronously(self.chunks())]

        self.assertEqual(async_to_sync(read_all)(), [b"data: 1\n\n", b"data: 2\n\n"])
        self.assertEqual(self.closed, [True])

    def test_closed_early(self):
        """A client that disconnects mid-stream closes the synchronous stream."""

        async def read_one() -> bytes:
            stream = stream_asynchronously(self.chunks())
            chunk = await anext(stream)
            await stream.aclose()
            return chunk

        self.assertEqual(async_to_sync(read_one)(), b"data: 1\n\n")
        self.assertEqual(self.closed, [True])

    def test_iterator_without_close(self):
        """An iterator that can't be closed, e.g. a FileResponse's map, is read to its end."""

        async def read_all() -> list[bytes]:
            return [chunk async for chunk in stream_asynchronously(map(bytes, [b"a", b"b"]))]

        self.assertEqual(async_to_sync(read_all)(), [b"a", b"b"])
