"""
Provides :class:`TavilySearchProvider`, the Tavily Search API as a web search api of the WebsearchPlugin.

See https://docs.tavily.com/documentation/api-reference/endpoint/search.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.enum import (
    WebsearchProvider,
    WebsearchSafeSearch,
)
from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.backoffice.llmtool.runner.http import fetch_with_runner
from smarter.lib.typing import SmarterDictType

from .base import SearchProvider
from .search import (
    MAX_RESPONSE_BYTES,
    MAX_SNIPPET_LENGTH,
    MAX_TITLE_LENGTH,
    SearchRequest,
    SearchResult,
    clean_text,
)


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
