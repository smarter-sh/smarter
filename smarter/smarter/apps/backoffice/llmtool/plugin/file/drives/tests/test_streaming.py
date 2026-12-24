"""Test :class:`smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.StreamedFile`."""

from unittest import mock

import httpx2

from smarter.apps.backoffice.llmtool.plugin.file.drives.streaming import (
    StreamedFile,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

STREAMING = "smarter.apps.backoffice.llmtool.plugin.file.drives.streaming"


class TestStreamedFile(SmarterTestBase):
    """A streamed file yields its bytes in chunks, stops at the cap, and closes its response and client once."""

    def streamed(self, content: bytes) -> tuple[StreamedFile, mock.MagicMock]:
        """Return a streamed file of the content, with a client that records whether it was closed."""
        client = mock.MagicMock(spec=httpx2.Client)
        response = httpx2.Response(200, content=content)
        streamed = StreamedFile(
            name="a.bin", content_type="application/octet-stream", size=None, client=client, response=response
        )
        return streamed, client

    def test_chunks(self):
        """The chunks are the file's bytes, and the file is closed at the end."""
        streamed, client = self.streamed(b"x" * (StreamedFile.CHUNK_BYTES + 10))
        chunks = list(streamed.chunks())
        self.assertEqual(len(chunks), 2)
        self.assertEqual(sum(len(chunk) for chunk in chunks), StreamedFile.CHUNK_BYTES + 10)
        self.assertTrue(streamed.closed)
        client.close.assert_called_once()

    def test_stops_at_the_cap(self):
        """A file whose size the drive didn't report stops at the cap, with a warning."""
        streamed, _ = self.streamed(b"x" * 100)
        with mock.patch(f"{STREAMING}.MAX_STREAMED_FILE_BYTES", 10), mock.patch.object(StreamedFile, "CHUNK_BYTES", 4):
            with mock.patch(f"{STREAMING}.logger") as logger:
                sent = b"".join(streamed.chunks())
        self.assertEqual(sent, b"x" * 8)
        logger.warning.assert_called_once()

    def test_close_once(self):
        """Closing twice closes the client once."""
        streamed, client = self.streamed(b"abc")
        streamed.close()
        streamed.close()
        client.close.assert_called_once()
