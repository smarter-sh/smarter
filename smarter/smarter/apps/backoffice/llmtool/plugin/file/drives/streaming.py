"""
Streaming a cloud drive's file through Smarter, to the browser.

A drive whose temporary download urls Smarter can't, or won't, hand to the browser, e.g. OneDrive, whose
pre-authenticated urls Microsoft retires, and Google Drive, whose downloads need the service account's token, has its
files streamed by the ``/files/<token>/`` view instead (ADR-040, rule 6). The drive opens the download as an httpx2
response that isn't read yet, and wraps it in a :class:`StreamedFile`, which the view's ``StreamingHttpResponse``
reads chunk by chunk, so a file never sits in memory whole.

A streamed file holds a process for the length of the download, so its size is capped at
:data:`MAX_STREAMED_FILE_BYTES`: a drive that reports a larger file is refused before the download starts, by
:meth:`~smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive.require_streamable_size`, and a file whose size
the drive doesn't report, e.g. a Google Docs export, stops at the cap.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import ClassVar, Optional

import httpx2

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])

MAX_STREAMED_FILE_BYTES = 50 * 1024 * 1024
"""
The largest file, in bytes, that Smarter streams from a cloud drive to the browser: 50 MB.

Those files pass through the application, which holds a process for the length of the download, so a larger file
answers with an error that says to open it in the drive. A file of a drive that redirects, e.g. Dropbox, or of a bucket,
is opened from the provider's own url, whatever its size.
"""


@dataclass
class StreamedFile:
    """
    A file that Smarter streams from a drive to the browser, as an open http response.

    :meth:`chunks` yields its bytes, up to :data:`MAX_STREAMED_FILE_BYTES`, then closes the response and its client.
    The caller that doesn't read it calls :meth:`close`.
    """

    CHUNK_BYTES: ClassVar[int] = 64 * 1024
    """The size of each chunk of a streamed file, in bytes."""

    name: str
    content_type: str
    size: Optional[int]
    client: httpx2.Client
    response: httpx2.Response
    closed: bool = field(default=False)

    def chunks(self) -> Iterator[bytes]:
        """
        Yield the file's bytes, and close the response at the end.

        A file whose size the drive didn't report, e.g. an export, stops at :data:`MAX_STREAMED_FILE_BYTES`.

        :yields: The next chunk.
        """
        sent = 0
        try:
            for chunk in self.response.iter_bytes(self.CHUNK_BYTES):
                sent += len(chunk)
                if sent > MAX_STREAMED_FILE_BYTES:
                    logger.warning("stopped streaming %s at %s bytes, the most Smarter streams.", self.name, sent)
                    break
                yield chunk
        finally:
            self.close()

    def close(self) -> None:
        """Close the response and its client."""
        if self.closed:
            return
        self.closed = True
        self.response.close()
        self.client.close()


__all__ = ["MAX_STREAMED_FILE_BYTES", "StreamedFile"]
