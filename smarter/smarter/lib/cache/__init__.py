"""
The integration of the cache-results package, which caches the results of functions in Redis.

Smarter caches through the PyPI package `cache-results <https://docs.cache-results.smarter.sh/>`__:

.. code-block:: python

    from cache_results import cache_results, lazy_cache

The package depends only on Django. This subpackage contains what Smarter adds to it:

- :mod:`~smarter.lib.cache.hooks`: the functions named by the ``CACHE_RESULTS`` setting, for logging and cache keys.
- :mod:`~smarter.lib.cache.client`: the Redis client, which fails fast while Redis is unreachable.
- :mod:`~smarter.lib.cache.exceptions`: the exceptions that indicate that the cache is unavailable.
- :mod:`~smarter.lib.cache.tool_results`: the cache of the results of LLM tool calls.
- :mod:`~smarter.lib.cache.broadcast`: messages between processes, over Redis Pub/Sub.
"""
