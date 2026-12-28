"""
Asynchronous streaming of synchronous iterators under ASGI.

Under ASGI, Django reads the entire content of a :class:`~django.http.StreamingHttpResponse` into memory if it is a
synchronous iterator, and issues the warning "StreamingHttpResponse must consume synchronous iterators in order to serve
them asynchronously". :func:`stream_asynchronously` converts the iterator to an asynchronous one, whose chunks are sent
as they become available.
"""

from typing import AsyncGenerator, Iterator, Optional

from asgiref.sync import sync_to_async


def _next_chunk(chunks: Iterator[bytes]) -> Optional[bytes]:
    """
    Return the next chunk of a synchronous stream.

    :param chunks: The synchronous iterator.
    :returns: The next chunk, or None if the stream is exhausted.
    """
    return next(chunks, None)


async def stream_asynchronously(chunks: Iterator[bytes]) -> AsyncGenerator[bytes, None]:
    """
    Convert a synchronous iterator, e.g. a file or the event stream of an LLM provider, to an asynchronous one.

    Each chunk is read in the request's thread, and yielded immediately. When the stream ends or the client disconnects,
    the iterator is closed in the same thread, if it has a ``close()`` method. The ``finally`` block of a generator is
    thereby executed, in which the Proxy, for example, records the charges.

    :param chunks: The synchronous iterator.
    :returns: An asynchronous iterator of the same chunks.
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
