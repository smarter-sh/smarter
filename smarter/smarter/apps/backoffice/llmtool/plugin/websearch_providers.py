"""
Web search APIs for the WebsearchPlugin.

Each web search API is wrapped by a :class:`SearchProvider`, which translates a
:class:`SearchRequest` into the API's request, and the API's response into a list of
:class:`SearchResult`. Every provider returns results in the same form, so that the LLM
sees the same fields regardless of the API, and can cite each result by its URL.

**Providers:**

- ``brave``: the Brave Search API, https://brave.com/search/api/
- ``tavily``: the Tavily Search API, which is designed for LLMs, https://tavily.com

The plugin's domain policy is passed to each API, so that the API restricts its results,
and is also applied to the results that the API returns, so that the policy is enforced
even if an API ignores it.

.. note::

    **Experimental.** The WebsearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlparse

from cache_results import cache_results

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.enum import (
    WebsearchProvider,
    WebsearchSafeSearch,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    DomainPolicy,
    url_host,
)
from smarter.apps.backoffice.llmtool.runner.http import fetch_with_runner
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from . import safe_http

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])

MAX_SNIPPET_LENGTH = 1000
MAX_TITLE_LENGTH = 300
MAX_RESPONSE_BYTES = 5_000_000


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
        """The host of the result's URL."""
        return url_host(self.url)

    def to_dict(self) -> SmarterDictType:
        """Return the result as a dict for the LLM, omitting empty fields."""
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


class SearchProvider(ABC):
    """A web search API."""

    name: str = ""

    def search(
        self, request: SearchRequest, api_key_secret_id: Optional[int], cache_ttl: int = 0
    ) -> tuple[list[SearchResult], bool]:
        """
        Search the web.

        The web search API's response, from :py:meth:`request`, is cached for ``cache_ttl``
        seconds, keyed on the provider, the search, and the api key Secret's id, never on the
        api key itself. Failed requests are never cached.

        :param request: The search.
        :param api_key_secret_id: The id of the Secret that holds the web search API's api key.
        :param cache_ttl: Seconds to cache the API response. 0 disables caching.
        :return: The results, which satisfy the request's domain policy, and True if the API
            response was served from the cache.
        :raises WebsearchError: If the api key is unavailable, or the search fails.
        """
        cached = True

        @cache_results(timeout=cache_ttl)
        def get_response(
            provider: str, request: SearchRequest, api_key_secret_id: Optional[int]
        ) -> safe_http.SafeResponse:
            nonlocal cached
            cached = False
            # failures raise, so that they are never cached.
            return self.request(request, api_key_secret_id)

        try:
            response = get_response(self.name, request, api_key_secret_id)
        except safe_http.SafeHttpError as e:
            raise WebsearchError(describe_http_error(self.name, e)) from e
        try:
            data = json.loads(response.content)
        except (ValueError, UnicodeDecodeError) as e:
            raise WebsearchError(f"the {self.name} web search api returned an invalid response.") from e
        if not isinstance(data, dict):
            raise WebsearchError(f"the {self.name} web search api returned an invalid response.")
        return post_filter(self.parse(data), request), cached

    @staticmethod
    def api_key(api_key_secret_id: Optional[int]) -> str:
        """
        Return the web search API's api key, read from its Secret.

        Providers read the api key here, from the Secret's id, so that the api key itself is
        never passed to :py:meth:`request`, whose arguments become a cache key.

        :param api_key_secret_id: The id of the Secret that holds the api key.
        :return: The api key.
        :raises WebsearchError: If the Secret does not exist, or cannot be read.
        """
        secret = Secret.objects.filter(pk=api_key_secret_id).first() if api_key_secret_id else None
        try:
            api_key = secret.get_secret() if secret else None
        except SmarterValueError as e:
            logger.error("the api key Secret could not be read: %s", e)
            api_key = None
        if not api_key:
            raise WebsearchError("the web search api key is unavailable.")
        return api_key

    @staticmethod
    def site_operators(policy: DomainPolicy) -> str:
        """Return search operators that apply a domain policy, for APIs that support them in queries."""
        operators = []
        if policy.allowed:
            sites = " OR ".join(f"site:{domain}" for domain in policy.allowed)
            operators.append(f"({sites})" if len(policy.allowed) > 1 else sites)
        operators.extend(f"-site:{domain}" for domain in policy.blocked)
        return " ".join(operators)

    @abstractmethod
    def request(self, request: SearchRequest, api_key_secret_id: Optional[int]) -> safe_http.SafeResponse:
        """
        Make the web search API request.

        :param request: The search.
        :param api_key_secret_id: The id of the Secret that holds the api key. See :py:meth:`api_key`.
        :raises WebsearchError: If the api key is unavailable.
        :raises SafeHttpError: If the request fails.
        """

    @abstractmethod
    def parse(self, data: SmarterDictType) -> list[SearchResult]:
        """Parse the web search API response."""


class BraveSearchProvider(SearchProvider):
    """
    The Brave Search API.

    https://api-dashboard.search.brave.com/app/documentation/web-search/get-started
    """

    name = WebsearchProvider.BRAVE.value
    url = "https://api.search.brave.com/res/v1/web/search"
    freshness = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}

    def request(self, request: SearchRequest, api_key_secret_id: Optional[int]) -> safe_http.SafeResponse:
        """
        Make a GET request to the Brave Search API, with the domain policy as ``site:`` operators in the query.

        :param request: The search.
        :param api_key_secret_id: The id of the Secret that holds the api key.
        :returns: The API's response.
        :raises WebsearchError: If the api key is unavailable.
        :raises SafeHttpError: If the request fails.
        """
        api_key = self.api_key(api_key_secret_id)
        query = request.query
        operators = self.site_operators(request.policy)
        if operators:
            query = f"{query} {operators}"
        params: SmarterDictType = {
            "q": query,
            # request extra results, since some may be removed by the domain policy
            "count": min(20, request.max_results * 2),
            "safesearch": request.safe_search,
        }
        if request.country:
            params["country"] = request.country.upper()
        if request.language:
            params["search_lang"] = request.language
        if request.freshness:
            params["freshness"] = self.freshness[request.freshness]
        return fetch_with_runner(
            self.url,
            headers={"Accept": "application/json", "X-Subscription-Token": api_key},
            params=params,
            timeout=request.timeout,
            max_bytes=MAX_RESPONSE_BYTES,
        )

    def parse(self, data: SmarterDictType) -> list[SearchResult]:
        """
        Parse the Brave Search API response's ``web.results``, skipping results without a URL.

        :param data: The API's JSON response.
        :returns: The results.
        """
        web = data.get("web") or {}
        results = web.get("results") if isinstance(web, dict) else None
        search_results = []
        for item in results or []:
            if not isinstance(item, dict) or not item.get("url"):
                continue
            published = item.get("page_age")
            if not published:
                published = item.get("age")
            if not published:
                published = None
            search_result = SearchResult(
                title=clean_text(item.get("title"), MAX_TITLE_LENGTH),
                url=str(item.get("url") or ""),
                snippet=clean_text(item.get("description"), MAX_SNIPPET_LENGTH),
                published=published,
            )
            search_results.append(search_result)
        return search_results


class TavilySearchProvider(SearchProvider):
    """
    The Tavily Search API, which is designed for LLMs.

    https://docs.tavily.com/documentation/api-reference/endpoint/search

    .. note::

        Tavily localizes results by country name rather than by country code, so the plugin's
        ``country`` is not passed to Tavily.
    """

    name = WebsearchProvider.TAVILY.value
    url = "https://api.tavily.com/search"

    def request(self, request: SearchRequest, api_key_secret_id: Optional[int]) -> safe_http.SafeResponse:
        """
        Make a POST request to the Tavily Search API, with the domain policy as included and excluded domains.

        :param request: The search.
        :param api_key_secret_id: The id of the Secret that holds the api key.
        :returns: The API's response.
        :raises WebsearchError: If the api key is unavailable.
        :raises SafeHttpError: If the request fails.
        """
        api_key = self.api_key(api_key_secret_id)
        body: SmarterDictType = {
            "query": request.query,
            "max_results": min(20, request.max_results * 2),
            "topic": "general",
            "search_depth": "basic",
            "include_answer": False,
            "include_raw_content": False,
            "include_published_date": True,
            "safe_search": request.safe_search != WebsearchSafeSearch.OFF.value,
        }
        if request.policy.allowed:
            body["include_domains"] = list(request.policy.allowed)
        if request.policy.blocked:
            body["exclude_domains"] = list(request.policy.blocked)
        if request.freshness:
            body["time_range"] = request.freshness
        if request.language:
            body["language"] = request.language
        return fetch_with_runner(
            self.url,
            method="POST",
            headers={"Accept": "application/json", "Authorization": f"Bearer {api_key}"},
            json_body=body,
            timeout=request.timeout,
            max_bytes=MAX_RESPONSE_BYTES,
        )

    def parse(self, data: SmarterDictType) -> list[SearchResult]:
        """
        Parse the Tavily Search API response's ``results``, skipping results without a URL.

        :param data: The API's JSON response.
        :returns: The results.
        """
        results = data.get("results") or []
        search_results = []
        for item in results:
            if not isinstance(item, dict) or not item.get("url"):
                continue
            published = item.get("published_date") or None
            search_result = SearchResult(
                title=clean_text(item.get("title"), MAX_TITLE_LENGTH),
                url=str(item.get("url") or ""),
                snippet=clean_text(item.get("content"), MAX_SNIPPET_LENGTH),
                published=published,
            )
            search_results.append(search_result)
        return search_results


PROVIDERS: dict[str, SearchProvider] = {
    WebsearchProvider.BRAVE.value: BraveSearchProvider(),
    WebsearchProvider.TAVILY.value: TavilySearchProvider(),
}


def get_provider(name: str) -> SearchProvider:
    """
    Return the web search API with the given name.

    :raises WebsearchError: If the name is not a supported web search API.
    """
    try:
        return PROVIDERS[name]
    except KeyError as e:
        raise WebsearchError(f"unsupported web search api: {name}") from e
