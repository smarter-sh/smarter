# pylint: disable=E0402,unused-wildcard-import,wildcard-import
"""
The Django settings that all environments on AWS have in common.

They extend :mod:`smarter.settings.base`, and the settings module of each environment, e.g.
:mod:`smarter.settings.prod`, extends them.
"""

import sys
from typing import TYPE_CHECKING

from smarter.common.conf import smarter_settings
from smarter.common.utils.redis_url import redis_server_url, redis_url_with_database
from smarter.lib.logging import getSmarterLogger

from .base import *

logger = getSmarterLogger(__name__)
logger.debug("Loading smarter.settings.base_aws")
redis_host = (
    f"{smarter_settings.platform_shared_resource_identifier}-redis-master."
    f"{smarter_settings.environment_namespace}.svc.cluster.local:6379"
)
"""The host and port of the Redis server that the Helm chart deploys."""

default_redis_server = redis_server_url(
    redis_host,
    smarter_settings.subsystem_redis_username,
    smarter_settings.require_redis_password().get_secret_value(),
)
"""
The url of the Redis server, with the credentials of this process and without a database.

smarter-infrastructure generates a password for each environment, and stores it in the Kubernetes Secret
``smarter-redis-password``. There is no default, because Redis contains the Celery queues and the user sessions. The
restricted workers have Redis users of their own (ADR-030).
"""

default_redis_location = f"{default_redis_server}/1"
"""The Redis database of the cache."""

default_broker_location = f"{default_redis_server}/0"
"""The Redis database of the Celery broker, which is separate, so that clearing the cache doesn't delete the queues."""

cache_location = default_redis_location
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": cache_location,
        "KEY_PREFIX": CACHE_KEY_PREFIX,
        "OPTIONS": CACHE_OPTIONS,
    },
    "sessions": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": redis_url_with_database(cache_location, 2),
        "OPTIONS": CACHE_OPTIONS,
    },
}
"""
The caches of the platform, which are in Redis.

The sessions have a database of their own, so that clearing the default cache doesn't sign users out. To use another
Redis server, set ``DJANGO_CACHES``, which must include both caches, and ``DJANGO_CELERY_BROKER_URL``. See
:mod:`smarter.settings.utils.overrides`.
"""

SESSION_ENGINE = "django.contrib.sessions.backends.cache"
"""User sessions are stored in the cache."""

SESSION_CACHE_ALIAS = "sessions"
"""The cache that contains the user sessions."""

CELERY_BROKER_URL = default_broker_location
"""The url of the Celery broker."""

CELERY_REDBEAT_REDIS_URL = CELERY_BROKER_URL
"""
The Redis database of the RedBeat schedule, which is that of the broker.

An override of the broker with ``DJANGO_CELERY_BROKER_URL`` applies to it too. See ``DERIVED_SETTINGS`` in
:mod:`smarter.settings.utils.overrides`.
"""

CELERY_BEAT_SCHEDULER = "redbeat.RedBeatScheduler"
"""The scheduler of Celery Beat, which keeps its schedule in Redis."""

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
"""
The header that identifies a request that the client sent over HTTPS.

Traefik terminates TLS, and forwards the request over HTTP with the original scheme in ``X-Forwarded-Proto``. It
overwrites the value that a client sends, so the header is trustworthy. ``request.is_secure()`` and
``request.build_absolute_uri()`` depend on it.
"""

CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https?://[\w-]+\.(\d+-\d+-\d+)\.api\.smarter\.sh$",
    r"^https?://[\w-]+\.platform\.smarter\.sh$",
    r"^https?://[\w-]+\.api\.smarter\.sh$",
]
"""Patterns of the origins that may send cross-origin requests, e.g. the hosts of deployed LLMClients."""

CSRF_COOKIE_SECURE = True
"""The browser sends the CSRF cookie only over HTTPS, the only protocol that the platform serves."""

CSRF_COOKIE_SAMESITE = "Lax"
"""The browser doesn't send the CSRF cookie with cross-site subrequests."""

SESSION_COOKIE_SECURE = True
"""The browser sends the session cookie only over HTTPS, the only protocol that the platform serves."""

SESSION_COOKIE_SAMESITE = "Lax"
"""The browser doesn't send the session cookie with cross-site subrequests."""

SESSION_COOKIE_HTTPONLY = True
"""JavaScript can't read the session cookie."""

ENVIRONMENT_DOMAIN = smarter_settings.environment_platform_domain
"""The domain of the web console, e.g. ``alpha.platform.example.com``."""

ENVIRONMENT_API_DOMAIN = smarter_settings.environment_api_domain
"""The domain of the api, e.g. ``alpha.api.platform.example.com``."""

SMTP_SENDER = smarter_settings.subsystem_smtp_sender or ENVIRONMENT_DOMAIN
"""The domain that the platform's email is sent from."""

SMTP_FROM_EMAIL = smarter_settings.subsystem_smtp_from_email or "no-reply@" + SMTP_SENDER
"""The sender's address of the platform's email."""

CORS_ALLOWED_ORIGINS += [
    f"http://{host}" for host in [ENVIRONMENT_DOMAIN, ENVIRONMENT_API_DOMAIN, smarter_settings.environment_cdn_domain]
]
CORS_ALLOWED_ORIGINS += [
    f"https://{host}" for host in [ENVIRONMENT_DOMAIN, ENVIRONMENT_API_DOMAIN, smarter_settings.environment_cdn_domain]
]

CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in smarter_settings.allowed_hosts]
"""The origins that may send unsafe requests, which are the platform's own hosts.

Django requires a scheme.
"""

if smarter_settings.platform_settings_output or "manage.py" not in sys.argv[0]:
    cache_backend = CACHES.get("default", {}).get("BACKEND", "not configured")
    # only the name of the backend: the urls in CACHES contain the Redis password.
    logger.debug("Cache backend: %s", cache_backend)
    if cache_backend != "django_redis.cache.RedisCache":
        logger.warning("Recommended cache backend is django_redis.cache.RedisCache")


# mypy can't evaluate a computed __all__, and would then treat a star import of this
# module as importing nothing. It skips this block, and exports every public name.
if not TYPE_CHECKING:
    __all__ = [
        name
        for name, value in globals().items()
        if name.isupper()
        and not name.startswith("_")
        and not hasattr(value, "__file__")
        and not callable(value)
        and value is not sys.modules[__name__]
    ]  # type: ignore[reportUnsupportedDunderAll]
