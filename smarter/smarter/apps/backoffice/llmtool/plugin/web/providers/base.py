"""Provides :class:`SearchProvider`, the base class of the web search apis."""

from abc import ABC, abstractmethod
from typing import Optional

from cache_results import cache_results

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    DomainPolicy,
)
from smarter.apps.backoffice.llmtool.plugin import safe_http
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .search import (
    SearchRequest,
    SearchResult,
    WebsearchError,
    describe_http_error,
    post_filter,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class SearchProvider(ABC):
    """
    The base class of the web search apis.

    A subclass sets the api's name, and implements :meth:`request`, which sends a search, and :meth:`parse`, which reads
    the response. :meth:`search` joins the two: it caches the response, and enforces the domain policy on the results,
    so that no subclass has to.
    """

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
        :returns: The results, which satisfy the request's domain policy, and True if the API
            response was served from the cache.
        :raises WebsearchError: If the api key is unavailable, or the search fails.
        """
        cached = True

        @cache_results(timeout=cache_ttl)
        def get_response(
            provider: str, request: SearchRequest, api_key_secret_id: Optional[int]
        ) -> safe_http.SafeResponse:
            """
            Send the search to the provider.

            The response is cached.

            :param provider: The provider's name, which is part of the cache key.
            :param request: The search.
            :param api_key_secret_id: The id of the Secret that holds the api key, rather than the key, so that the key
                is never part of the cache key.
            :returns: The response. A failure raises an exception, and isn't cached.
            """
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
        :returns: The api key.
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
        """
        Return search operators that apply a domain policy, for APIs that support them in queries.

        :param policy: The domain policy.
        :returns: The operators, e.g. ``site:example.com -site:example.org``, or an empty string.
        """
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
        :returns: The response.
        :raises WebsearchError: If the api key is unavailable.
        :raises SafeHttpError: If the request fails.
        """

    @abstractmethod
    def parse(self, data: SmarterDictType) -> list[SearchResult]:
        """
        Parse the web search API response.

        :param data: The response's JSON.
        :returns: The results.
        """
