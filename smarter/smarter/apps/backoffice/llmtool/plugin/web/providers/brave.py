"""
Provides :class:`BraveSearchProvider`, the Brave Search API as a web search api of the WebsearchPlugin.

See https://api-dashboard.search.brave.com/app/documentation/web-search/get-started.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.enum import (
    WebsearchProvider,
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
