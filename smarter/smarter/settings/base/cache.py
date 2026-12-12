"""Cache settings: Redis's connection options, the caches, ``@cache_results`` and the session store."""

import django

from smarter.common.conf import smarter_settings
from smarter.common.utils.redis_url import redis_server_url

CACHE_SOCKET_CONNECT_TIMEOUT = 2
"""Seconds to wait to connect to Redis, the cache and session store, before the request fails."""

CACHE_SOCKET_TIMEOUT = 5
"""
Seconds to wait for Redis to answer a command before it fails.

Without it, redis-py waits forever, so a Redis that stalls would hold every request's thread, since
every request reads its session from the cache.
"""

REDIS_HEALTH_CHECK_INTERVAL = 25
"""
Seconds that a pooled Redis connection may sit idle before redis-py PINGs it, before reusing it.

When Redis restarts, e.g. when its pod moves to another node, the connections in each process's
pool still point at the old server. Without a health check, the first command on each of them fails,
e.g. ``Error 32 while writing to socket. Broken pipe.``, and the request that sent it answers 500.
With it, redis-py PINGs a connection that has been idle longer than this, finds that it is dead, and
reconnects, so the request succeeds. The cache, the Celery broker and RedBeat use it.
"""

CACHE_CIRCUIT_BREAKER_SECONDS = 5
"""
Seconds that the cache fails fast, without trying Redis, after a command couldn't reach it.

Without it, while Redis drops packets, every cache call waits out :data:`CACHE_SOCKET_CONNECT_TIMEOUT`
or :data:`CACHE_SOCKET_TIMEOUT`, and a request makes about 25 of them, so it takes minutes (issue
#1096). After this many seconds, one command tries Redis again, and caching resumes when it
succeeds. See :mod:`smarter.lib.cache.client`.
"""

CACHE_OPTIONS = {
    "CLIENT_CLASS": "smarter.lib.cache.client.CircuitBreakerClient",
    "CIRCUIT_BREAKER_SECONDS": CACHE_CIRCUIT_BREAKER_SECONDS,
    "SOCKET_CONNECT_TIMEOUT": CACHE_SOCKET_CONNECT_TIMEOUT,
    "SOCKET_TIMEOUT": CACHE_SOCKET_TIMEOUT,
    "CONNECTION_POOL_KWARGS": {
        "health_check_interval": REDIS_HEALTH_CHECK_INTERVAL,
        "socket_keepalive": True,
    },
}
"""
The OPTIONS of the Redis cache in every environment.

``CLIENT_CLASS`` is django-redis's ``DefaultClient`` with a circuit breaker, so that while Redis
can't be reached, the cache fails at once rather than waiting out a timeout on every call (see
:data:`CACHE_CIRCUIT_BREAKER_SECONDS`). ``CONNECTION_POOL_KWARGS`` makes each pooled connection
survive a Redis restart: a health check before an idle connection is reused (see
:data:`REDIS_HEALTH_CHECK_INTERVAL`), and TCP keepalive, so that the kernel notices a connection
whose server vanished without closing it.
"""

CACHE_KEY_PREFIX = f"django{django.__version__}"
"""
The KEY_PREFIX of the ``default`` cache, e.g. ``django6.0.10``.

The cache pickles model instances (``@cache_results``, waffle), and Django only promises that a
pickled model instance can be loaded by the Django version that pickled it. During a rolling
update, pods on the old and the new Django version share one Redis, so without this prefix each
would load the other's instances. With it, a Django upgrade starts with a cold cache. The
``sessions`` cache has no prefix, so that an upgrade doesn't log anyone out: sessions hold no
model instances.
"""

local_redis_server = redis_server_url(
    "smarter-redis:6379",
    smarter_settings.subsystem_redis_username,
    smarter_settings.require_redis_password().get_secret_value(),
)
"""
The url of docker-compose's smarter-redis, with this process's credentials, without a database.

Lower case, so that it is never a Django setting: it holds the password.

Every process authenticates as Redis's ``default`` user, with ``subsystem_redis_password``, except the
tool worker, which is given its own user, ``tools`` (``subsystem_redis_username``), whose ACL lets it
touch only its own keys (ADR-030, rule 8). :mod:`smarter.settings.base_aws` replaces it with the
environment's Redis.
"""

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{local_redis_server}/1",
        "KEY_PREFIX": CACHE_KEY_PREFIX,
        "OPTIONS": CACHE_OPTIONS,
    },
    "sessions": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{local_redis_server}/2",
        "OPTIONS": CACHE_OPTIONS,
    },
}

"""
The Django cache configuration for Smarter, using Redis as the cache backend.

``default`` holds the application's cached objects, in Redis database 1. ``sessions``
holds user sessions, in database 2 of the same server, so that ``cache.clear()``, e.g.
from ``manage.py reset_cache``, doesn't log anyone out. See :data:`SESSION_CACHE_ALIAS`.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#caches
- https://github.com/smarter-sh/smarter/blob/main/docker-compose.yml
- https://artifacthub.io/packages/helm/project-smarter/smarter
"""

CACHE_RESULTS = {
    "CACHE_ALIAS": "default",
    "TIMEOUT": smarter_settings.subsystem_cache_expiration,
    "KEY_ENCODER": "smarter.lib.cache.hooks.SmarterCacheKeyEncoder",
    "LOGGING_ENABLED": "smarter.lib.cache.hooks.logging_enabled",
    "VERBOSE_LOGGING": "smarter.lib.cache.hooks.verbose_logging",
    "LOG_PREFIX": "cache_results.colors.log_prefix",
}
"""
The configuration of the ``@cache_results`` decorator.

Its default timeout is ``smarter_settings.subsystem_cache_expiration``, the hooks in
``smarter.lib.cache.hooks`` connect it to the ``CACHE_LOGGING`` waffle switch
and Pydantic cache key arguments, and log messages are colored by the package's
``cache_results.colors.log_prefix``. Every entry
is described in :mod:`cache_results.conf`, the settings of the cache-results package.
"""

SESSION_ENGINE = "django.contrib.sessions.backends.cache"
"""
The Django session engine configuration for Smarter, using the cache backend.

(Redis) for session storage. Storing sessions in Redis will preserve user sessions
across multiple web server instances in a load-balanced environment, and also
insulates from sessions being lost due to redeployments or restarts of web server.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-engine
"""

SESSION_CACHE_ALIAS = "sessions"
"""
The cache that holds user sessions: its own Redis database, apart from the application's.

cached objects, so that clearing the ``default`` cache doesn't log users out.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#session-cache-alias
"""
