"""
A WebsearchPlugin's two operations: searching the web, and reading a page.

Both return what the LLM reads, with a note that it is untrusted, and send the signals of
:mod:`smarter.apps.backoffice.llmtool.signals.websearch`.
"""

from typing import Any, Optional

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.const import (
    MAX_QUERY_LENGTH,
    MAX_URL_LENGTH,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.enum import (
    WebsearchFreshness,
    WebsearchOperation,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    DomainPolicy,
)
from smarter.apps.backoffice.llmtool.models import PluginDataWebsearch
from smarter.apps.backoffice.llmtool.plugin.web.fetch.fetcher import fetch_page
from smarter.apps.backoffice.llmtool.plugin.web.fetch.page import WebFetchError
from smarter.apps.backoffice.llmtool.plugin.web.providers import get_provider
from smarter.apps.backoffice.llmtool.plugin.web.providers.search import (
    SearchRequest,
    WebsearchError,
)
from smarter.apps.backoffice.llmtool.signals import (
    websearch_failed,
    websearch_fetched,
    websearch_searched,
)
from smarter.lib.typing import SmarterDictType

from .common import FETCH_NOTE, SEARCH_FETCH_NOTE, SEARCH_NOTE
from .records import WebsearchPluginRecords


class WebsearchPluginOperations(WebsearchPluginRecords):
    """
    The part of a WebsearchPlugin that searches the web, and reads a page.

    :meth:`search` uses the manifest's search api, and :meth:`fetch` reads the page itself, through the tool runner.
    """

    def search(
        self, query: str, policy: DomainPolicy, max_results: Any = None, freshness: Any = None
    ) -> SmarterDictType:
        """
        Search the web.

        :param query: The search query.
        :param policy: The domain policy for this search.
        :param max_results: The maximum number of results, up to the plugin's maximum.
        :param freshness: Restricts results to those published within the last day, week, month or year.
        :returns: The search results, or an error.
        """
        operation = WebsearchOperation.SEARCH.value
        plugin_data: PluginDataWebsearch = self.plugin_data  # type: ignore[assignment]
        query = " ".join(query.split())
        if len(query) > MAX_QUERY_LENGTH:
            return self.error_response(operation, query[:100], f"query must be at most {MAX_QUERY_LENGTH} characters.")
        if max_results is None:
            max_results = plugin_data.search_max_results
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return self.error_response(operation, query, "max_results must be an integer.")
        max_results = max(1, min(max_results, plugin_data.search_max_results))
        freshness = freshness or plugin_data.search_freshness
        if freshness is not None and freshness not in WebsearchFreshness.all():
            return self.error_response(operation, query, f"freshness must be one of {WebsearchFreshness.all()}.")

        request = SearchRequest(
            query=query,
            max_results=max_results,
            policy=policy,
            safe_search=plugin_data.search_safe_search,
            country=plugin_data.search_country,
            language=plugin_data.search_language,
            freshness=freshness,
            timeout=plugin_data.timeout,
        )
        provider_name = str(plugin_data.search_provider)
        try:
            if not plugin_data.search_enabled:
                raise WebsearchError("the web search api key is unavailable.")
            search_results, cached = get_provider(provider_name).search(
                request, plugin_data.search_api_key_id, cache_ttl=plugin_data.cache_ttl  # type: ignore[attr-defined]
            )
            results = [result.to_dict() for result in search_results]
        except WebsearchError as e:
            return self.error_response(operation, query, str(e))

        websearch_searched.send(
            sender=self.__class__,
            plugin=self,
            query=query,
            provider=provider_name,
            result_count=len(results),
            cached=cached,
        )
        retval: SmarterDictType = {"operation": operation, "query": query, "results": results}
        if not results:
            retval["note"] = "The search returned no results. Try a different query."
        else:
            retval["note"] = SEARCH_FETCH_NOTE if plugin_data.fetch_enabled else SEARCH_NOTE
        return retval

    def fetch(self, url: str, policy: DomainPolicy) -> SmarterDictType:
        """
        Read a web page.

        :param url: The URL of the page.
        :param policy: The domain policy for this fetch.
        :returns: The page, or an error.
        """
        operation = WebsearchOperation.FETCH.value
        plugin_data: PluginDataWebsearch = self.plugin_data  # type: ignore[assignment]
        try:
            page = fetch_page(
                url,
                policy=policy,
                max_characters=plugin_data.fetch_max_characters,
                timeout=plugin_data.timeout,
                respect_robots_txt=plugin_data.fetch_respect_robots_txt,
                cache_ttl=plugin_data.cache_ttl,
            )
        except WebFetchError as e:
            return self.error_response(operation, url.strip()[:MAX_URL_LENGTH], str(e))
        retval = {
            "operation": operation,
            "url": page.url,
            "final_url": page.final_url,
            "title": page.title,
            "content_type": page.content_type,
            "content": page.content,
            "truncated": page.truncated,
            "retrieved_at": page.retrieved_at.isoformat(),
            "note": FETCH_NOTE,
        }

        websearch_fetched.send(
            sender=self.__class__,
            plugin=self,
            url=retval["url"],
            final_url=retval["final_url"],
            characters=len(page.content),
            truncated=retval["truncated"],
            cached=page.cached,
        )
        return retval

    # -------------------------------------------------------------------------
    # tool calls
    # -------------------------------------------------------------------------
    def error_response(self, operation: str, target: Optional[str], error: str) -> SmarterDictType:
        """
        Return an error to the LLM, and send the websearch_failed signal.

        :param operation: ``search`` or ``fetch``, or ``None`` if the operation could not be determined.
        :param target: The query or url.
        :param error: A description of the error, which must not contain secrets.
        :returns: The error, with the operation, and the query or url.
        """
        websearch_failed.send(sender=self.__class__, plugin=self, operation=operation, target=target, error=error)
        retval: SmarterDictType = {"operation": operation, "error": error}
        if target:
            retval["url" if operation == WebsearchOperation.FETCH.value else "query"] = target
        return retval
