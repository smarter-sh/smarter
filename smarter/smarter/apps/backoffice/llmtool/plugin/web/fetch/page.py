"""
Provides :class:`FetchedPage`, a page that was read, :class:`WebFetchError`, and the helpers for its url and text.

- :func:`normalize_url`: the url to read;
- :func:`decode`: a response's text;
- :func:`truncate`: the text, cut to the plugin's limit.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse, urlunparse

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.const import (
    MAX_URL_LENGTH,
)
from smarter.common.exceptions import SmarterValueError

from .const import TRUNCATION_MARKER


class WebFetchError(SmarterValueError):
    """Raised when a web page cannot be read.

    The message is safe to show to the LLM.
    """


@dataclass
class FetchedPage:
    """
    A web page.

    :ivar url: The requested URL, after upgrading http to https.
    :ivar final_url: The URL of the page that was read, after any redirects. The LLM should cite it.
    :ivar title: The page title, if any.
    :ivar content: The page's main content, as Markdown for HTML, and as text for other formats.
    :ivar content_type: The media type of the page, e.g. ``text/html``.
    :ivar truncated: True if the content was truncated.
    :ivar retrieved_at: When the page was read.
    :ivar cached: True if the page was served from the cache.
    """

    url: str
    final_url: str
    title: Optional[str]
    content: str
    content_type: str
    truncated: bool = False
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    cached: bool = False


def normalize_url(url: str) -> str:
    """
    Normalize a URL to read: upgrade http to https, and remove the fragment.

    :param url: The URL.
    :returns: The normalized URL.
    :raises WebFetchError: If the value is not an http(s) URL with a host, or is too long.
    """
    if not isinstance(url, str) or not url.strip():
        raise WebFetchError("url must be a non-empty string.")
    url = url.strip()
    if len(url) > MAX_URL_LENGTH:
        raise WebFetchError(f"url must be at most {MAX_URL_LENGTH} characters.")
    try:
        parsed = urlparse(url)
    except ValueError as e:
        raise WebFetchError(f"invalid url: {url}") from e
    if parsed.scheme not in ("http", "https"):
        raise WebFetchError(f"only http and https urls can be read: {url}")
    if not parsed.hostname:
        raise WebFetchError(f"url has no host: {url}")
    return urlunparse(parsed._replace(scheme="https", fragment=""))


def decode(content: bytes, charset: Optional[str]) -> str:
    """
    Decode a response body, falling back to UTF-8.

    :param content: The response body.
    :param charset: The character set that the server declared, or None for UTF-8. An unknown one falls back to UTF-8.
    :returns: The text, with undecodable bytes replaced.
    """
    try:
        return content.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


def truncate(content: str, max_characters: int) -> tuple[str, bool]:
    """
    Truncate content to a maximum number of characters, at a word boundary if possible.

    :param content: The content.
    :param max_characters: The maximum number of characters, before ``TRUNCATION_MARKER`` is appended.
    :returns: The content, ending with ``TRUNCATION_MARKER`` if it was cut, and whether it was cut.
    """
    if len(content) <= max_characters:
        return content, False
    cut = content[:max_characters]
    boundary = max(cut.rfind(" "), cut.rfind("\n"))
    if boundary > max_characters * 0.8:
        cut = cut[:boundary]
    return cut.rstrip() + TRUNCATION_MARKER, True
