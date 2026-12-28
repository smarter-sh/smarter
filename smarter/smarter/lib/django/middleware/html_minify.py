# pylint: disable=unused-argument
"""
Middleware that removes comments from HTML responses.

:class:`HTMLMinifyMiddleware` parses each HTML page that contains comments with BeautifulSoup, removes them, and updates
the ``Content-Length`` header. It doesn't collapse whitespace, or minify JavaScript and CSS. Malformed HTML may be
serialized differently from the original.

The following responses aren't modified:

- File responses, streaming responses and responses without content.
- Responses whose content type isn't ``text/html``.
- Paths in :attr:`~HTMLMinifyMiddleware.SKIP_PATHS`, or that match :attr:`~HTMLMinifyMiddleware.SKIP_PATH_PREFIXES` or
  :attr:`~HTMLMinifyMiddleware.SKIP_SUFFIXES`.
- XML documents, such as RSS feeds and sitemaps.
- Pages that can't be parsed. The error is logged.

The middleware is enabled by the ``ENABLE_MIDDLEWARE_HTML_MINIFY`` waffle switch, and supports both sync and async mode.
In async mode, pages are parsed in a worker thread.
"""

from __future__ import annotations

from collections.abc import Awaitable
from functools import cached_property

from asgiref.sync import sync_to_async
from bs4 import BeautifulSoup, Comment
from django.http import FileResponse, HttpRequest, HttpResponseBase

from smarter.common.mixins import SmarterHelperMixin, SmarterMiddlewareMixin
from smarter.lib import logging
from smarter.lib.django import waffle

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.MIDDLEWARE_LOGGING])
if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_HTML_MINIFY):
    logger.debug(
        "is %s",
        SmarterHelperMixin().formatted_state_ready,
    )
else:
    logger.debug(
        "is %s. Enable with Django waffle in the admin console.",
        SmarterHelperMixin().formatted_state_not_ready,
    )


class HTMLMinifyMiddleware(SmarterMiddlewareMixin):
    """
    Remove the comments from HTML pages before they are sent to the browser.

    Templates contain comments for developers, which make pages larger and shouldn't be public. If a page can't be
    parsed, the original response is returned. :mod:`smarter.lib.django.middleware.html_minify` lists the responses that
    aren't modified.
    """

    SKIP_PATH_PREFIXES = (
        "/static/",
        "/media/",
        "/api/",
    )
    """The beginnings of the paths whose responses aren't modified: static files, media files and the api."""

    SKIP_PATHS = frozenset(
        {
            "/robots.txt",
            "/favicon.ico",
            "/sitemap.xml",
        }
    )
    """Individual paths whose responses aren't modified."""

    SKIP_SUFFIXES = (
        ".xml",
        ".rss",
        ".feed",
    )
    """The endings of the paths whose responses aren't modified, which are those of XML documents and feeds."""

    XML_PREFIXES = (
        "<?xml",
        "<rss",
        "<feed",
        "<sitemap",
    )
    """The beginnings of a response that identify it as XML, even if its content type is ``text/html``."""

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Process a request in sync mode, or delegate to :meth:`__acall__` in async mode.

        :param request: The HTTP request.
        :returns: The response, or a coroutine in async mode. It isn't modified if the path is exempt from middleware,
            e.g. a health check, or if the switch is inactive.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return self.get_response(request)

        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_HTML_MINIFY):
            return self.get_response(request)

        response = super().__call__(request)
        # process_response() always returns a response, so the view is never called twice.
        return self.process_response(request, response)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Process a request in async mode.

        :param request: The HTTP request.
        :returns: The response. It isn't modified if the switch is inactive.
        """
        if not await waffle.async_switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_HTML_MINIFY):
            return await super().__acall__(request)

        response = await super().__acall__(request)
        response = await self.async_process_response(request, response)
        return response

    @cached_property
    def formatted_class_name(self) -> str:
        """The formatted name of the class for log messages, including the id of the instance."""
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def process_response(self, request: HttpRequest, response):
        """
        Remove the comments from a response, unless :meth:`should_skip` returns True.

        :param request: The HTTP request.
        :param response: The response.
        :returns: The same response.
        """
        if self.should_skip(request, response):
            return response

        return self.minify_response(response)

    async def async_process_response(self, request, response):
        """
        Asynchronous version of :meth:`process_response`, which parses the page in a worker thread.

        :param request: The HTTP request.
        :param response: The response.
        :returns: The same response.
        """
        if self.should_skip(request, response):
            return response

        # Parsing html is pure CPU work that touches no database, so it needn't wait for
        # Django's one thread-sensitive thread, which every ORM call from async code shares.
        return await sync_to_async(self.minify_response, thread_sensitive=False)(response)

    def should_skip(self, request: HttpRequest, response) -> bool:
        """
        Return whether a response must not be modified.

        :param request: The HTTP request.
        :param response: The response.
        :returns: True for file, streaming, empty and non-HTML responses, and for excluded paths.
        """

        if isinstance(response, FileResponse):
            return True

        if getattr(response, "streaming", False):
            return True

        if not hasattr(response, "content"):
            return True

        # the header and path checks come before reading the content, which joins the body.
        content_type = response.get("Content-Type", "").lower()

        if "text/html" not in content_type:
            return True

        path = str(getattr(request, "path", "")).lower()

        if path in self.SKIP_PATHS:
            return True

        if path.endswith(self.SKIP_SUFFIXES) or path.startswith(self.SKIP_PATH_PREFIXES):
            return True

        return not response.content

    def minify_response(self, response):
        """
        Remove the comments from an HTML response.

        A page without comments is returned without being parsed, since parsing takes several milliseconds.

        :param response: The HTML response.
        :returns: The same response. Its content is unchanged if it has no comments, is XML, or can't be parsed.
        """

        try:

            html = self.decode_content(response.content)

            if self.looks_like_xml(html):
                return response

            if "<!--" not in html:
                return response

            soup = BeautifulSoup(html, "lxml")
            self.remove_comments(soup)
            minified_html = self.serialize_html(soup)
            response.content = minified_html.encode("utf-8")
            response["Content-Length"] = str(len(response.content))

        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("failed to minify HTML: %s", exc)

        return response

    @staticmethod
    def decode_content(content) -> str:
        """
        Decode the content of a response as UTF-8, and remove leading whitespace.

        :param content: The content, as bytes or text.
        :returns: The text. Invalid bytes are replaced with the Unicode replacement character.
        """

        if isinstance(content, bytes):
            return content.decode("utf-8", errors="replace").lstrip()

        return str(content).lstrip()

    @classmethod
    def looks_like_xml(cls, html: str) -> bool:
        """
        Return whether a document is XML, such as an RSS or Atom feed or a sitemap.

        :param html: The document, without leading whitespace.
        :returns: True if the document starts with one of :attr:`XML_PREFIXES`.
        """

        # only the start of the document matters, so don't lowercase all of it.
        return html[:16].lower().startswith(cls.XML_PREFIXES)

    @staticmethod
    def remove_comments(soup: BeautifulSoup) -> None:
        """
        Remove all comments from a parsed document, in place.

        :param soup: The parsed document.
        """

        for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
            comment.extract()

    @staticmethod
    def serialize_html(soup: BeautifulSoup) -> str:
        """
        Serialize a parsed document with BeautifulSoup's ``minimal`` formatter.

        :param soup: The parsed document.
        :returns: The HTML.
        """

        return soup.decode(formatter="minimal")
