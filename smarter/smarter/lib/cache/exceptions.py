"""
The exceptions that indicate that the cache is unavailable.

:data:`cache_results.lazy_cache` has the same API as Django's cache, and propagates the exceptions of its backend. Code
that handles a request, and can work without the cache, should catch :data:`CACHE_EXCEPTIONS`, log a single warning
without a traceback, and continue. For example, it treats a failed read as a cache miss, and a failed rate limit check
as permission to proceed. Otherwise, every request would fail with a 500 response during a Redis outage.

The module imports only django-redis and redis, so that the modules that :mod:`smarter.lib.logging` depends on, such as
:mod:`smarter.lib.django.waffle.is_active`, can import it without a circular import.
"""

from django_redis.exceptions import ConnectionInterrupted
from redis.exceptions import RedisError

CACHE_EXCEPTIONS: tuple[type[BaseException], ...] = (ConnectionInterrupted, RedisError)
"""The exceptions that a cache operation raises when Redis is unavailable, or returns an error."""


__all__ = ["CACHE_EXCEPTIONS"]
