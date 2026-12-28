"""
Middleware that serves static files with WhiteNoise, and streams all file responses under ASGI.

WhiteNoise, ``django.views.static.serve`` and :class:`~django.http.FileResponse` read files with synchronous iterators.
Under ASGI, Django reads such an iterator into memory completely before it sends the response, and issues a warning.
:class:`SmarterWhiteNoiseMiddleware` replaces it with an asynchronous iterator.
"""

from typing import Iterator, cast

from django.core.handlers.asgi import ASGIRequest
from django.http import FileResponse, HttpRequest
from django.http.response import HttpResponseBase
from whitenoise.middleware import WhiteNoiseMiddleware

from smarter.lib.django.http.streaming import stream_asynchronously

FILE_CHUNK_SIZE = 64 * 1024
"""
The number of bytes that are read from a file at a time.

Each read requires a switch to the request's thread, so the value is larger than Django's default of 4096. It equals the
maximum size of a message from Django's ASGI handler.
"""


class SmarterWhiteNoiseMiddleware(WhiteNoiseMiddleware):
    """
    WhiteNoise's middleware, extended to stream file responses under ASGI.

    It applies to the static files that WhiteNoise serves, and to every :class:`~django.http.FileResponse` from the
    views and the middleware after it, e.g. for ``/site.webmanifest`` and ``/favicon.png``. Under WSGI, responses aren't
    modified.

    **Example**

    Add it to the ``MIDDLEWARE`` setting, in place of WhiteNoise's own class::

        MIDDLEWARE = [
            ...
            'smarter.lib.django.middleware.static_files.SmarterWhiteNoiseMiddleware',
            ...
        ]
    """

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Serve a static file or call the next middleware, and make the content of a file response asynchronous.

        :param request: The HTTP request.
        :returns: The response.
        """
        response = super().__call__(request)
        if not isinstance(request, ASGIRequest):
            return response
        if not isinstance(response, FileResponse):
            return response
        if response.is_async:
            return response
        # the response still closes its file: Django closes it once the response is sent, or the client disconnects.
        response.block_size = FILE_CHUNK_SIZE
        # not is_async, so its content is a synchronous iterator.
        chunks = cast(Iterator[bytes], response.streaming_content)
        response.streaming_content = stream_asynchronously(chunks)
        return response


__all__ = ["FILE_CHUNK_SIZE", "SmarterWhiteNoiseMiddleware"]
