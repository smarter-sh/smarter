"""
The request, the results and the error of a web search, whichever api performs it.

Each api's class builds a :class:`SearchResult` from its response, with :func:`clean_text`. :func:`post_filter` then
enforces the plugin's domain policy on them, whether or not the api applied it.
"""

from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlparse

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.enum import (
    WebsearchSafeSearch,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    DomainPolicy,
    url_host,
)
from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import SmarterDictType

MAX_SNIPPET_LENGTH = 1000
"""The most characters of a result's excerpt."""


MAX_TITLE_LENGTH = 300
"""The most characters of a result's title."""


MAX_RESPONSE_BYTES = 5_000_000
"""The largest response of a web search api that is read."""


class WebsearchError(SmarterValueError):
    """Raised when a web search cannot be performed.

    The message is safe to show to the LLM.
    """


# pylint: disable=too-many-instance-attributes
@dataclass(frozen=True)
class SearchRequest:
    """
    A web search.

    :ivar query: The search query.
    :ivar max_results: The maximum number of results.
    :ivar policy: The domain policy that results must satisfy.
    :ivar safe_search: Adult content filtering: off, moderate or strict.
    :ivar country: An ISO 3166-1 alpha-2 country code, to localize results.
    :ivar language: An ISO 639-1 language code, to localize results.
    :ivar freshness: Restricts results to those published within the last day, week, month or year.
    :ivar timeout: Seconds to wait for the web search API.
    """

    query: str
    max_results: int
    policy: DomainPolicy = DomainPolicy()
    safe_search: str = WebsearchSafeSearch.MODERATE.value
    country: Optional[str] = None
    language: Optional[str] = None
    freshness: Optional[str] = None
    timeout: float = safe_http.DEFAULT_TIMEOUT


@dataclass(frozen=True)
class SearchResult:
    """
    A web search result.

    :ivar title: The title of the web page.
    :ivar url: The URL of the web page, which the LLM should cite.
    :ivar snippet: An excerpt of the web page that is relevant to the query.
    :ivar published: When the web page was published or updated, as reported by the API, if known.
    """

    title: str
    url: str
    snippet: str
    published: Optional[str] = None

    @property
    def domain(self) -> Optional[str]:
        """Return the host of the result's URL."""
        return url_host(self.url)

    def to_dict(self) -> SmarterDictType:
        """
        Return the result as a dict for the LLM, omitting empty fields.

        :returns: The title, the url and the excerpt, and, if it is known, when the page was published.
        """
        retval: SmarterDictType = {"title": self.title, "url": self.url, "snippet": self.snippet}
        if self.published:
            retval["published"] = self.published
        return retval


def clean_text(value: Any, max_length: int) -> str:
    """
    Return a value as single-line text, truncated to a maximum length.

    :param value: The value, e.g. a title from a web search API. None and other falsy values
        become an empty string.
    :param max_length: The maximum length. Longer text is cut, and ends with an ellipsis.
    :returns: The text, with runs of whitespace collapsed to single spaces.
    """
    text = " ".join(str(value or "").split())
    return text if len(text) <= max_length else text[: max_length - 1].rstrip() + "…"


def post_filter(results: list[SearchResult], request: SearchRequest) -> list[SearchResult]:
    """
    Enforce the domain policy on search results, remove duplicate and non-http(s) URLs, and limit the number of results.

    :param results: The web search API's results, in its order.
    :param request: The search, whose domain policy and maximum number of results apply.
    :returns: The results that remain, in their original order. URLs that differ only by a
        trailing slash are duplicates, and the first is kept.
    """
    filtered: list[SearchResult] = []
    seen: set[str] = set()
    for result in results:
        if urlparse(result.url).scheme not in ("http", "https"):
            continue
        if not request.policy.permits_url(result.url):
            continue
        key = result.url.rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        filtered.append(result)
        if len(filtered) >= request.max_results:
            break
    return filtered


def describe_http_error(provider: str, error: safe_http.SafeHttpError) -> str:
    """
    Describe a failed web search API request, without disclosing the api key.

    :param provider: The web search API's name, e.g. ``brave``.
    :param error: The failed request's error, with its HTTP status code, if any.
    :returns: A message for the LLM.
    """
    if error.status_code in (401, 403):
        return f"the {provider} web search api rejected the plugin's api key."
    if error.status_code == 429:
        return f"the {provider} web search api rate limit was exceeded. Try again later."
    if error.status_code:
        return f"the {provider} web search api responded with HTTP {error.status_code}."
    return f"the {provider} web search api could not be reached."
