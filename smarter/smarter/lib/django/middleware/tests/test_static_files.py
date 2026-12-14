"""Test :mod:`smarter.lib.django.middleware.static_files`."""

import tempfile
import warnings
from http import HTTPStatus
from pathlib import Path
from typing import Iterator, cast

from asgiref.sync import async_to_sync
from django.conf import settings
from django.http import FileResponse, HttpResponse, StreamingHttpResponse
from django.test import (
    AsyncClient,
    AsyncRequestFactory,
    RequestFactory,
    override_settings,
)

from smarter.lib.django.middleware.static_files import (
    FILE_CHUNK_SIZE,
    SmarterWhiteNoiseMiddleware,
)
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.narrowing import http_response

CONTENT = b"0123456789" * 20000
"""A static file of several chunks."""


async def read_chunks(response: StreamingHttpResponse) -> list[bytes]:
    """Read a response as Django's ASGI handler does, then close it."""
    chunks = [chunk async for chunk in response]
    response.close()
    return chunks


class TestSmarterWhiteNoiseMiddleware(SmarterTestBase):
    """Test :class:`smarter.lib.django.middleware.static_files.SmarterWhiteNoiseMiddleware`."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "big.txt"
        self.file.write_bytes(CONTENT)
        overrides = override_settings(
            STATIC_ROOT=folder.name,
            STATIC_URL="/static/",
            WHITENOISE_AUTOREFRESH=False,
            WHITENOISE_USE_FINDERS=False,
        )
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.middleware = SmarterWhiteNoiseMiddleware(lambda request: HttpResponse("next"))

    def read(self, response) -> list[bytes]:
        """Read a response under ASGI, and fail on any warning, e.g. Django's about synchronous iterators."""
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            return async_to_sync(read_chunks)(cast(StreamingHttpResponse, response))

    def test_static_file(self):
        """A static file is streamed in chunks, with no warning, and closed."""
        response = cast(FileResponse, self.middleware(AsyncRequestFactory().get("/static/big.txt")))
        self.assertTrue(response.is_async)
        self.assertEqual(response["Content-Length"], str(len(CONTENT)))
        chunks = self.read(response)
        self.assertEqual(b"".join(chunks), CONTENT)
        self.assertEqual(len(chunks[0]), FILE_CHUNK_SIZE)

    def test_range(self):
        """A range request gets its part of the file, as a 206."""
        request = AsyncRequestFactory().get("/static/big.txt", headers={"range": "bytes=5-14"})
        response = self.middleware(request)
        self.assertEqual(response.status_code, HTTPStatus.PARTIAL_CONTENT)
        self.assertEqual(self.read(response), [CONTENT[5:15]])

    def test_no_body(self):
        """A HEAD request's response has no file, and is still served with no warning."""
        response = self.middleware(AsyncRequestFactory().head("/static/big.txt"))
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(self.read(response), [])

    def test_file_response_of_a_view(self):
        """A view's FileResponse is streamed too, and its file is closed with the response."""
        file = self.file.open("rb")
        middleware = SmarterWhiteNoiseMiddleware(lambda request: FileResponse(file))
        response = middleware(AsyncRequestFactory().get("/a-view/"))
        self.assertEqual(b"".join(self.read(response)), CONTENT)
        self.assertTrue(file.closed)

    def test_other_responses_are_unchanged(self):
        """A response that isn't a file, or that is asynchronous already, is returned as it is."""
        response = self.middleware(AsyncRequestFactory().get("/a-view/"))
        self.assertEqual(http_response(response).content, b"next")

        async def content():
            yield b"already asynchronous"

        streamed = FileResponse(content())
        middleware = SmarterWhiteNoiseMiddleware(lambda request: streamed)
        response = middleware(AsyncRequestFactory().get("/a-view/"))
        self.assertIs(response, streamed)
        self.assertEqual(self.read(response), [b"already asynchronous"])

    def test_wsgi(self):
        """Under WSGI, the response keeps its synchronous iterator."""
        response = cast(FileResponse, self.middleware(RequestFactory().get("/static/big.txt")))
        self.assertFalse(response.is_async)
        self.assertEqual(b"".join(cast(Iterator[bytes], response.streaming_content)), CONTENT)
        response.close()


class TestFileRoutes(SmarterTestBase):
    """The platform's own file routes are served with no warning, through all of its middleware (issue #1239)."""

    def test_no_warning(self):
        """Each route that serves a file answers with an asynchronous stream of the whole file."""

        async def get(path: str) -> tuple[int, bool, bytes]:
            response = cast(StreamingHttpResponse, await AsyncClient().get(path))
            content = b"".join([chunk async for chunk in response])
            return response.status_code, response.is_async, content

        paths = {
            "/site.webmanifest": "site.webmanifest",
            "/apple-touch-icon.png": "images/logo/apple-touch-icon.png",
            "/apple-touch-icon-precomposed.png": "images/logo/apple-touch-icon.png",
            "/favicon.png": "images/logo/favicon.ico",
        }
        for path, file in paths.items():
            with self.subTest(path=path), warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                status, is_async, content = async_to_sync(get)(path)
                self.assertEqual(status, HTTPStatus.OK)
                self.assertTrue(is_async)
                self.assertEqual(content, (Path(settings.STATIC_ROOT) / file).read_bytes())
                messages = [str(warning.message) for warning in caught]
                self.assertFalse([message for message in messages if "StreamingHttpResponse" in message])
