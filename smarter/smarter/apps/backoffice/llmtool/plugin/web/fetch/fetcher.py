"""
Reads a web page for the LLM.

:func:`fetch_page` checks that the plugin's domain policy and the website's robots.txt permit reading the page, on every
redirect too, requests it through the tool runner, and returns its main content as text. The response is cached.
"""

from datetime import datetime, timezone
from typing import Optional

from cache_results import cache_results

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    DomainPolicy,
    url_host,
)
from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.backoffice.llmtool.runner import get_tool_runner
from smarter.apps.backoffice.llmtool.runner.http import value_to_response
from smarter.common.conf import smarter_settings
from smarter.lib import json

from .const import HTML_TYPES, JSON_TYPES, SUPPORTED_TYPES
from .markdown import html_to_markdown
from .page import FetchedPage, WebFetchError, decode, normalize_url, truncate
from .robots import robots_permit
from .tool_call import WebFetchToolCall


def fetch_page_response(
    url: str, allowed: tuple[str, ...], blocked: tuple[str, ...], respect_robots_txt: bool, timeout: float
) -> safe_http.SafeResponse:
    """
    Fetch a page through the tool runner, as a :class:`WebFetchToolCall`.

    :param url: The page's url.
    :param allowed: The domains that may be read. If empty, all may.
    :param blocked: The domains that may not be read.
    :param respect_robots_txt: Whether to obey each website's robots.txt.
    :param timeout: How long the request may take, in seconds.
    :returns: The response.
    :raises SafeHttpError: If the page, or a redirect, is refused or can't be read.
    """
    call = WebFetchToolCall(
        url=url,
        allowed=allowed,
        blocked=blocked,
        respect_robots_txt=respect_robots_txt,
        timeout=timeout,
    )
    result = get_tool_runner().run(call)
    if result.failure is not None:
        raise safe_http.SafeHttpError(result.failure, status_code=result.status_code)
    response = value_to_response(result.value, result.status_code or 0)
    return response


def _check_page_may_be_read(url: str, policy: DomainPolicy, respect_robots_txt: bool, timeout: float) -> None:
    """
    Check that the domain policy, and the website's robots.txt, permit reading a page, for :func:`fetch_page`.

    :param url: The normalized URL of the page.
    :param policy: The domain policy that the URL must satisfy.
    :param respect_robots_txt: Whether to obey the website's robots.txt.
    :param timeout: Seconds to wait for robots.txt.
    :raises WebFetchError: If the page may not be read.
    """
    if not policy.permits_url(url):
        raise WebFetchError(
            f"{url_host(url)} is not permitted by this plugin's domain policy. {policy.describe()}".strip()
        )
    if respect_robots_txt and not robots_permit(url, timeout):
        raise WebFetchError(f"the website's robots.txt does not permit reading {url}.")


def _page_title_and_content(response: safe_http.SafeResponse, content_type: str) -> tuple[Optional[str], str]:
    """
    Return a page's title and its content as text, for :func:`fetch_page`.

    A web page's main content is converted to Markdown, and JSON is indented.

    :param response: The page's response.
    :param content_type: The page's Content-Type, one of :data:`SUPPORTED_TYPES`.
    :returns: The page's title, which is None unless it is a web page, and its content.
    """
    title: Optional[str] = None
    if content_type in HTML_TYPES:
        title, content = html_to_markdown(response.content, response.url, response.charset)
        return title, content
    content = decode(response.content, response.charset).strip()
    if content_type in JSON_TYPES:
        try:
            content = json.dumps(json.loads(content), indent=2, ensure_ascii=False)
        except ValueError:
            pass
    return title, content


# pylint: disable=too-many-arguments
def fetch_page(
    url: str,
    *,
    policy: DomainPolicy = DomainPolicy(),
    max_characters: int = 20_000,
    timeout: float = safe_http.DEFAULT_TIMEOUT,
    respect_robots_txt: bool = True,
    cache_ttl: int = smarter_settings.subsystem_cache_expiration,
) -> FetchedPage:
    """
    Read a web page, and return its main content.

    The HTTP response is cached for ``cache_ttl`` seconds, keyed on the URL and on everything
    that decides whether its redirects may be followed: the domain policy and
    ``respect_robots_txt``. Failed requests are never cached.

    :param url: The URL of the page.
    :param policy: The domain policy that the URL, and any redirects, must satisfy.
    :param max_characters: The maximum number of characters of content to return.
    :param timeout: Seconds to wait for each request.
    :param respect_robots_txt: Whether to obey the website's robots.txt.
    :param cache_ttl: Seconds to cache the HTTP response. 0 disables caching.
    :returns: The page.
    :raises WebFetchError: If the page cannot be read. The message is safe to show to the LLM.

    **Example:**

    .. code-block:: python

        page = fetch_page("https://docs.python.org/3/library/json.html", max_characters=5000)
        page.title  # 'json — JSON encoder and decoder — Python 3 documentation'
    """
    url = normalize_url(url)
    _check_page_may_be_read(url, policy, respect_robots_txt, timeout)
    cached = True

    @cache_results(timeout=cache_ttl)
    def get_response(
        url: str, allowed: tuple[str, ...], blocked: tuple[str, ...], respect_robots_txt: bool
    ) -> tuple[safe_http.SafeResponse, datetime]:
        """
        Request the page.

        The response is cached, by everything that decides which redirects may be followed.

        :param url: The URL of the page.
        :param allowed: The domains that the policy allows.
        :param blocked: The domains that the policy blocks.
        :param respect_robots_txt: Whether to obey the website's robots.txt.
        :returns: The response, and the time at which it was received.
        :raises SafeHttpError: If the request fails, which isn't cached.
        """
        nonlocal cached
        cached = False
        # failures raise SafeHttpError, so that they are never cached. Through the tool runner: the
        # page is one that the LLM chose.
        response = fetch_page_response(url, allowed, blocked, respect_robots_txt, timeout)
        return response, datetime.now(timezone.utc)

    try:
        response, retrieved_at = get_response(url, policy.allowed, policy.blocked, respect_robots_txt)
    except safe_http.SafeHttpError as e:
        if e.status_code:
            raise WebFetchError(f"{url} could not be read: HTTP {e.status_code}.") from e
        raise WebFetchError(f"{url} could not be read: {e}") from e

    content_type = response.content_type or "text/html"
    if content_type not in SUPPORTED_TYPES:
        raise WebFetchError(
            f"{response.url} is {content_type}, which cannot be read. Only web pages and text formats can be read."
        )
    title, content = _page_title_and_content(response, content_type)
    content, truncated = truncate(content, max_characters)
    return FetchedPage(
        url=url,
        final_url=response.url,
        title=title,
        content=content,
        content_type=content_type,
        truncated=truncated,
        retrieved_at=retrieved_at,
        cached=cached,
    )
