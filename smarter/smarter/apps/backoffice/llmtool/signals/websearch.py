"""
The signals of WebsearchPlugin searches and page reads.

Each search or page read sends one of them.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.websearch` log them.
"""

from django.dispatch import Signal

websearch_searched = Signal()
"""
Sent when a WebsearchPlugin searches the web.

Experimental.

:param plugin: The WebsearchPlugin instance.
:param query: The search query.
:param provider: The web search API, e.g. ``brave``.
:param result_count: The number of results returned to the LLM.
:param cached: True if the results were served from the cache.

.. code-block:: python

    websearch_searched.send(sender=self.__class__, plugin=self, query=query, provider="brave", result_count=5, cached=False)
"""

websearch_fetched = Signal()
"""
Sent when a WebsearchPlugin reads a web page.

Experimental.

:param plugin: The WebsearchPlugin instance.
:param url: The requested URL.
:param final_url: The URL of the page that was read, after any redirects.
:param characters: The number of characters of content returned to the LLM.
:param truncated: True if the content was truncated.
:param cached: True if the page was served from the cache.

.. code-block:: python

    websearch_fetched.send(sender=self.__class__, plugin=self, url=url, final_url=final_url, characters=1234, truncated=False, cached=False)
"""

websearch_failed = Signal()
"""
Sent when a WebsearchPlugin cannot perform a search or read a web page.

Experimental.

:param plugin: The WebsearchPlugin instance.
:param operation: ``search`` or ``fetch``.
:param target: The search query or URL.
:param error: A description of the error, which is also returned to the LLM.

.. code-block:: python

    websearch_failed.send(sender=self.__class__, plugin=self, operation="fetch", target=url, error="HTTP 404")
"""
