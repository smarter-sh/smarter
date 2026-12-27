"""
The signals of ImageSearchPlugin tool calls.

One tool call sends ``started``, then ``authenticated`` or ``authentication_failed`` if its request reaches Brave, then
``responded`` or ``failed``, and always ``completed``.

The receivers in :mod:`smarter.apps.backoffice.llmtool.receivers.image_search` log them.
"""

from django.dispatch import Signal

image_search_plugin_request_started = Signal()
"""
Sent when an ImageSearchPlugin tool call begins: an image search.

:param plugin: The ImageSearchPlugin instance.
:param function_args: The tool call's arguments, as the LLM sent them.

.. code-block:: python

    image_search_plugin_request_started.send(sender=self.__class__, plugin=self, function_args=function_args)
"""

image_search_plugin_authenticated = Signal()
"""
Sent when the Brave Image Search API accepts the plugin's api key, that is, responds with any status other than HTTP 401 or 403.

Not sent when the search results are served from the cache.

:param plugin: The ImageSearchPlugin instance.
:param provider: The image search API, ``brave``.

.. code-block:: python

    image_search_plugin_authenticated.send(sender=self.__class__, plugin=self, provider="brave")
"""

image_search_plugin_authentication_failed = Signal()
"""
Sent when the plugin's Brave Search API key Secret is missing or unreadable, or the Brave Image Search API rejects the key, with HTTP 401 or 403.

:param plugin: The ImageSearchPlugin instance.
:param provider: The image search API, ``brave``.
:param error: What went wrong. It never contains the api key.

.. code-block:: python

    image_search_plugin_authentication_failed.send(sender=self.__class__, plugin=self, provider="brave", error="the Brave Search API rejected the api key")
"""

image_search_plugin_responded = Signal()
"""
Sent when an ImageSearchPlugin tool call returns its response to the LLM.

:param plugin: The ImageSearchPlugin instance.
:param response: The image urls returned to the LLM.
:param cached: True if the search results were served from the cache. The filters and url validation run either way.
:param query: The search query.

.. code-block:: python

    image_search_plugin_responded.send(sender=self.__class__, plugin=self, response=["https://example.com/eagle.jpg"], cached=False, query="bald eagle")
"""

image_search_plugin_failed = Signal()
"""
Sent when an ImageSearchPlugin tool call fails, whether it raises or returns an empty response to the LLM.

:param plugin: The ImageSearchPlugin instance.
:param error: What went wrong. It never contains credentials.

.. code-block:: python

    image_search_plugin_failed.send(sender=self.__class__, plugin=self, error="the Brave Search API could not be reached.")
"""

image_search_plugin_request_completed = Signal()
"""
Sent when an ImageSearchPlugin tool call ends, successfully or not.

It is always the last signal of the call.

:param plugin: The ImageSearchPlugin instance.
:param success: False if image_search_plugin_failed was sent.
:param duration: The seconds that the tool call took.

.. code-block:: python

    image_search_plugin_request_completed.send(sender=self.__class__, plugin=self, success=True, duration=0.42)
"""
