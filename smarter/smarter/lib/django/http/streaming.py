"""
Serve a synchronous stream from the ASGI server, chunk by chunk.

Django serves a :class:`~django.http.StreamingHttpResponse` whose content is a synchronous iterator by
reading the whole iterator into memory first, with the warning "StreamingHttpResponse must consume
synchronous iterators in order to serve them asynchronously". :func:`stream_asynchronously` makes an
asynchronous iterator of it, whose chunks are sent as they are read.
"""

from typing import AsyncGenerator, Iterator, Optional

from asgiref.sync import sync_to_async


def _next_chunk(chunks: Iterator[bytes]) -> Optional[bytes]:
    """
    Read the next chunk of a stream, for :func:`stream_asynchronously`.

    :param chunks: The synchronous stream.
    :returns: The next chunk, or None when the stream has no more chunks.
    """
    return next(chunks, None)


async def stream_asynchronously(chunks: Iterator[bytes]) -> AsyncGenerator[bytes, None]:
    """
    Serve a synchronous stream, e.g. a provider's event stream read with httpx, or a file, as the ASGI server reads it.

    Each chunk is read in the request's own thread, the one where its view ran, and passed on as soon as
    it arrives. When the stream ends, or the client disconnects, the iterator is closed, if it can be,
    which runs its ``finally`` block, e.g. the Proxy's charges, in the same thread.

    :param chunks: The synchronous stream.
    :returns: The same chunks, as an asynchronous iterator.
    :rtype: AsyncGenerator[bytes, None]
    """
    read = sync_to_async(_next_chunk, thread_sensitive=True)
    try:
        while True:
            chunk = await read(chunks)
            if chunk is None:
                break
            yield chunk
    finally:
        close = getattr(chunks, "close", None)
        if close is not None:
            await sync_to_async(close, thread_sensitive=True)()


__all__ = ["stream_asynchronously"]
