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

The package's modules:

    - ``base``: :class:`~.base.SearchProvider`, the base class of every web search API.
    - ``brave``, ``tavily``: one module per web search API.
    - ``search``: a search's request, results and error.

:data:`PROVIDERS` lists the web search APIs by name, and :func:`get_provider` returns one.
"""

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.enum import (
    WebsearchProvider,
)

from .base import SearchProvider
from .brave import BraveSearchProvider
from .search import WebsearchError
from .tavily import TavilySearchProvider

PROVIDERS: dict[str, SearchProvider] = {
    WebsearchProvider.BRAVE.value: BraveSearchProvider(),
    WebsearchProvider.TAVILY.value: TavilySearchProvider(),
}
"""The web search apis, by the name that a manifest's ``provider`` gives."""


def get_provider(name: str) -> SearchProvider:
    """
    Return the web search API with the given name.

    :param name: The name, e.g. ``brave``.
    :returns: The web search API.
    :raises WebsearchError: If the name is not a supported web search API.
    """
    try:
        return PROVIDERS[name]
    except KeyError as e:
        raise WebsearchError(f"unsupported web search api: {name}") from e
