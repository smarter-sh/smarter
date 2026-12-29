"""
An ImageSearchPlugin's search.

The Brave Image Search API is asked for more images than are wanted, and its response is cached. The plugin's filters,
and a check that each url still serves an image, then leave as many as were asked for.
"""

from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from typing import Any, Optional

from cache_results import cache_results

from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.const import (
    BRAVE_IMAGE_SEARCH_URL,
    MAX_QUERY_LENGTH,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    DomainPolicy,
)
from smarter.apps.backoffice.llmtool.models import PluginDataImageSearch
from smarter.apps.backoffice.llmtool.plugin.request import PluginRequest
from smarter.apps.backoffice.llmtool.plugin.safe_http import SafeHttpError
from smarter.apps.backoffice.llmtool.plugin.web.providers.base import SearchProvider
from smarter.apps.backoffice.llmtool.runner import carry_tool_call_label
from smarter.apps.backoffice.llmtool.runner.http import fetch_with_runner
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from .brave import (
    BRAVE_MAX_COUNT,
    BRAVE_MIN_COUNT,
    BRAVE_PROVIDER,
    OVERFETCH_FACTOR,
    ImageResult,
    describe_brave_error,
    parse_brave_images,
)
from .common import MAX_RESPONSE_BYTES, SmarterImageSearchRequestError, should_log
from .records import ImageSearchPluginRecords
from .results import (
    file_type_of_content_type,
    file_type_of_url,
    is_https_url,
    personalized,
)
from .validation import MAX_VALIDATION_WORKERS, image_content_type

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class ImageSearchPluginSearch(ImageSearchPluginRecords):
    """
    The part of an ImageSearchPlugin that searches for images.

    :meth:`search` returns the urls. :meth:`brave_images` makes the request, :meth:`filtered_images` applies the
    manifest's filters, and :meth:`validated_urls` checks the urls.
    """

    def search(
        self,
        query: str,
        count: Any = None,
        llm_params: Optional[SmarterDictType] = None,
        plugin_request: Optional[PluginRequest] = None,
    ) -> list[str]:
        """
        Search for images.

        :param query: The search query.
        :param count: The maximum number of images, up to the plugin's ``count``, or, if the
            LLM may set every search parameter, up to :data:`MAX_COUNT`.
        :param llm_params: The other search parameters that the LLM set, which are used only
            if the plugin's ``llmSearchParams`` is true. See
            :py:meth:`PluginDataImageSearch.search_params`.
        :param plugin_request: The tool call's request lifecycle signals, if any. See :py:meth:`brave_images`.
        :returns: The https urls of a selection of the images found, ranked for a profiled visitor, otherwise in
            random order (see :func:`personalized`). Empty
            if none were found, the api key is missing, or the search failed.
        """
        plugin_data: PluginDataImageSearch = self.plugin_data  # type: ignore[assignment]
        query = " ".join(query.split())[:MAX_QUERY_LENGTH]
        if isinstance(count, bool) or not isinstance(count, int):
            count = None
        search_params = plugin_data.search_params(query=query, count=count, llm_params=llm_params)
        images = self.filtered_images(self.brave_images(search_params, plugin_request=plugin_request))
        images = personalized(images)
        return self.validated_urls(images, search_params["count"])

    def brave_images(
        self, search_params: SmarterDictType, plugin_request: Optional[PluginRequest] = None
    ) -> list[ImageResult]:
        """
        Search the Brave Image Search API.

        More images than wanted are requested, since many may be filtered out. The allowed
        domains are added to the query as ``site:`` operators, so that Brave searches them. The
        blocked domains are not, since Brave returns no results for some queries with several
        ``-site:`` operators: :py:meth:`filtered_images` removes their images instead.

        Brave's handling of ``site:`` operators is inconsistent. In live tests,
        ``giraffe (site:a.org OR site:b.org)`` returned no results, while the same query with
        five OR'ed sites, or with the two sites not in parentheses, returned 20. Relevance also
        drops as more allowed domains are OR'ed together, so keep the allowed list short.

        Responses are cached for the plugin's ``cacheTtl`` seconds, keyed on the exact query
        parameters sent to Brave, so the plugin's filters, which Smarter applies afterwards,
        are never part of the key. Failed requests are never cached.

        :param search_params: The query parameters, from :py:meth:`PluginDataImageSearch.search_params`.
        :param plugin_request: The tool call's request lifecycle signals, if any. Its
            authentication and failure signals are sent from here, and its ``cached`` is set.
        :returns: The images found, or an empty list if the api key is missing, or the search fails.
        """
        plugin_data: PluginDataImageSearch = self.plugin_data  # type: ignore[assignment]
        params = self._brave_query_params(search_params, plugin_data)

        # whether the images came from the Brave Image Search API, rather than from the cache.
        executed: list[bool] = []

        @cache_results(timeout=plugin_data.cache_ttl)
        def get_brave_images(
            q: str,
            count: int,
            country: Optional[str] = None,
            search_lang: Optional[str] = None,
            safesearch: Optional[str] = None,
            spellcheck: Optional[str] = None,
        ) -> list[ImageResult]:
            """
            Send a query to the Brave Image Search API, and parse its response.

            The result is cached.

            The parameters are those of the API, and the cache key. The api key is read inside the function, so that it
            is never part of the cache key.

            :param q: The query.
            :param count: The maximum number of images.
            :param country: The country whose results are preferred.
            :param search_lang: The language of the results.
            :param safesearch: The level of the adult content filter.
            :param spellcheck: Whether Brave corrects the spelling of the query.
            :returns: The images.
            :raises SmarterImageSearchRequestError: If the api key is missing or the request fails, which isn't cached.
            """
            executed.append(True)
            api_key = self._required_api_key(plugin_request)
            query_params = {
                "q": q,
                "count": count,
                "country": country,
                "search_lang": search_lang,
                "safesearch": safesearch,
                "spellcheck": spellcheck,
            }
            try:
                response = fetch_with_runner(
                    BRAVE_IMAGE_SEARCH_URL,
                    headers={"Accept": "application/json", "X-Subscription-Token": api_key},
                    params={key: value for key, value in query_params.items() if value is not None},
                    timeout=plugin_data.timeout,
                    max_bytes=MAX_RESPONSE_BYTES,
                )
            except SafeHttpError as e:
                logger.warning(
                    "plugin %s image search failed: %s",
                    self.name,
                    describe_brave_error(e),
                )
                self._signal_brave_error(plugin_request, e)
                raise SmarterImageSearchRequestError(describe_brave_error(e)) from e
            if plugin_request:
                plugin_request.authenticated(provider=BRAVE_PROVIDER)
            images = self._parsed_brave_images(response.content)
            return images

        try:
            retval = get_brave_images(**params)
        except SmarterImageSearchRequestError as e:
            if plugin_request:
                plugin_request.failed(error=str(e))
            return []
        if plugin_request:
            plugin_request.cached = not executed
        return retval

    @staticmethod
    def _brave_query_params(search_params: SmarterDictType, plugin_data: PluginDataImageSearch) -> SmarterDictType:
        """
        Return the query parameters to send to Brave, for :py:meth:`brave_images`.

        :param search_params: The query parameters, from :py:meth:`PluginDataImageSearch.search_params`.
        :param plugin_data: The plugin's data, whose allowed domains are added to the query.
        :returns: The parameters, with the allowed domains as ``site:`` operators in ``q``, and a ``count``
            of :data:`OVERFETCH_FACTOR` times as many images, between :data:`BRAVE_MIN_COUNT` and
            :data:`BRAVE_MAX_COUNT`.
        """
        params = dict(search_params)
        operators = SearchProvider.site_operators(DomainPolicy.create(allowed=plugin_data.allowed_domains))
        if operators:
            params["q"] = f"{params['q']} {operators}"
        params["count"] = min(BRAVE_MAX_COUNT, max(BRAVE_MIN_COUNT, params["count"] * OVERFETCH_FACTOR))
        return params

    @staticmethod
    def _signal_brave_error(plugin_request: Optional[PluginRequest], e: SafeHttpError) -> None:
        """
        Send the signal of whether Brave accepted the api key, for a failed request.

        A 401 or 403 status sends ``authentication_failed``; any other status sends
        ``authenticated``. No status, when the request did not reach Brave, sends neither.

        :param plugin_request: The tool call's request lifecycle signals, if any.
        :param e: The request's error.
        :returns: None
        """
        if plugin_request and e.status_code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            plugin_request.authentication_failed(provider=BRAVE_PROVIDER, error=describe_brave_error(e))
        elif plugin_request and e.status_code is not None:
            plugin_request.authenticated(provider=BRAVE_PROVIDER)

    def _parsed_brave_images(self, content: bytes) -> list[ImageResult]:
        """
        Return the images in a Brave Image Search API response.

        :param content: The response's body.
        :returns: The images.
        :raises SmarterImageSearchRequestError: If the body is not valid JSON.
        """
        try:
            return parse_brave_images(json.loads(content))
        except (ValueError, UnicodeDecodeError) as e:
            logger.warning(
                "plugin %s image search failed: the Brave Search API returned an invalid response.",
                self.name,
            )
            raise SmarterImageSearchRequestError("the Brave Search API returned an invalid response.") from e

    def filtered_images(self, images: list[ImageResult]) -> list[ImageResult]:
        """
        Apply the plugin's filters to the images, except for file types that only a request can determine.

        Images are removed if their url is not https or is a duplicate, their web page is not permitted by the domain
        policy, the image itself is on a blocked domain, they are smaller than the minimum size, or of unknown size when
        a minimum is set, or their url's file extension is not a permitted file type. Blocked domains apply to the image
        too, since a website's localized pages, e.g. on example.fr, often serve images from its main domain. Images
        without a file extension are kept for :py:meth:`validated_urls`, if url validation is enabled.

        :param images: The images found.
        :returns: The images that pass the filters, in order.
        """
        plugin_data: PluginDataImageSearch = self.plugin_data  # type: ignore[assignment]
        policy = plugin_data.domain_policy
        blocked = DomainPolicy.create(blocked=plugin_data.blocked_domains)
        file_types = plugin_data.file_types
        retval: list[ImageResult] = []
        seen: set[str] = set()
        for image in images:
            if not is_https_url(image.url) or image.url in seen:
                continue
            if (policy.allowed or policy.blocked) and not (image.page_url and policy.permits_url(image.page_url)):
                continue
            if not blocked.permits_url(image.url):
                continue
            if plugin_data.min_width and (image.width or 0) < plugin_data.min_width:
                continue
            if plugin_data.min_height and (image.height or 0) < plugin_data.min_height:
                continue
            if file_types:
                file_type = file_type_of_url(image.url)
                if file_type not in file_types and not (file_type is None and plugin_data.validate_urls):
                    continue
            seen.add(image.url)
            retval.append(image)
        return retval

    def validated_urls(self, images: list[ImageResult], count: int) -> list[str]:
        """
        Return the urls of up to ``count`` images, in order, that respond with HTTP 200, if validation is enabled.

        Images whose file type could not be determined from their url are checked against the
        permitted file types by the Content-Type of their response.

        :param images: The filtered images.
        :param count: The maximum number of urls to return.
        :returns: The urls.
        """
        plugin_data: PluginDataImageSearch = self.plugin_data  # type: ignore[assignment]
        if not plugin_data.validate_urls:
            return [image.url for image in images[:count]]
        file_types = plugin_data.file_types
        retval: list[str] = []
        # validate in batches, so that no more requests are made than needed.
        for start in range(0, len(images), MAX_VALIDATION_WORKERS):
            batch = images[start : start + MAX_VALIDATION_WORKERS]
            with ThreadPoolExecutor(max_workers=len(batch)) as executor:
                # each request is labeled like the tool call that it is part of, in the tool worker's log.
                labeled_content_type = carry_tool_call_label(image_content_type)
                content_types = list(
                    executor.map(lambda image: labeled_content_type(image.url, plugin_data.timeout), batch)
                )
            for image, content_type in zip(batch, content_types):
                if content_type is None:
                    logger.debug(
                        "%s is not available, or is not an image.",
                        image.url,
                    )
                    continue
                if file_types and file_type_of_url(image.url) is None:
                    if file_type_of_content_type(content_type) not in file_types:
                        continue
                retval.append(image.url)
                if len(retval) >= count:
                    return retval
        return retval
