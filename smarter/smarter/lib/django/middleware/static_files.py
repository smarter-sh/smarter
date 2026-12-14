"""
Middleware that serves static files with WhiteNoise, and streams every file response under ASGI.

WhiteNoise, ``django.views.static.serve`` and Django's :class:`~django.http.FileResponse` read files with
synchronous iterators. Under ASGI, Django reads such an iterator whole, into memory, before it sends
anything, and prints a warning to stderr. :class:`SmarterWhiteNoiseMiddleware` gives these responses an
asynchronous iterator instead.
"""

from typing import Iterator, cast

from django.core.handlers.asgi import ASGIRequest
from django.http import FileResponse, HttpRequest
from django.http.response import HttpResponseBase
from whitenoise.middleware import WhiteNoiseMiddleware

from smarter.lib.django.http.streaming import stream_asynchronously

FILE_CHUNK_SIZE = 64 * 1024
"""Bytes read from a file at a time.

Each read is a trip to the request's thread, so it is larger than Django's 4096. It is also the most that
Django's ASGI handler sends in one message.
"""


class SmarterWhiteNoiseMiddleware(WhiteNoiseMiddleware):
    """
    WhiteNoise's middleware, with file responses that are streamed under ASGI rather than read whole.

    It applies to the static files that WhiteNoise serves, and to every
    :class:`~django.http.FileResponse` of the views and middleware below it, e.g. ``/site.webmanifest``
    and ``/favicon.png``. Under WSGI, responses are unchanged.

    **Example**

    Add it to the Django project's middleware settings, in place of WhiteNoise's own::

        MIDDLEWARE = [
            ...
            'smarter.lib.django.middleware.static_files.SmarterWhiteNoiseMiddleware',
            ...
        ]
    """

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Serve a static file, or call the next handler, and make a file response's content asynchronous.

        :param request: The incoming request.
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
