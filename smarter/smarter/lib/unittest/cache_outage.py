"""
Simulate an outage of the cache.

Patch the ``lazy_cache`` of a module with :func:`unreachable_cache` to test its behavior while Redis is unavailable:

.. code-block:: python

    from smarter.lib.unittest.cache_outage import unreachable_cache

    with patch("smarter.lib.django.static_storage.lazy_cache", unreachable_cache()):
        self.assertFalse(is_uploaded(name))

See also :data:`smarter.lib.cache.exceptions.CACHE_EXCEPTIONS`.
"""

from unittest.mock import MagicMock

from django_redis.exceptions import ConnectionInterrupted
from redis.exceptions import TimeoutError as RedisTimeoutError

CACHE_METHODS = ("get", "set", "add", "incr", "delete", "touch", "get_many", "set_many", "delete_many")
"""The methods of the cache that raise an exception in :func:`unreachable_cache`."""


def cache_outage_error() -> ConnectionInterrupted:
    """
    Return the exception that django-redis raises if a connection to Redis times out.

    :returns: A ``ConnectionInterrupted`` exception whose cause is a redis ``TimeoutError``.
    """
    cause = RedisTimeoutError("Timeout connecting to server")
    error = ConnectionInterrupted(connection=None)
    error.__cause__ = cause
    return error


def unreachable_cache() -> MagicMock:
    """
    Return a mock cache whose methods raise :func:`cache_outage_error`.

    :returns: The mock.
    """
    cache = MagicMock()
    for method_name in CACHE_METHODS:
        method = getattr(cache, method_name)
        method.side_effect = cache_outage_error()
    return cache


__all__ = ["CACHE_METHODS", "cache_outage_error", "unreachable_cache"]
