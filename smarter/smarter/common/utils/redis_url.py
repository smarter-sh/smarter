"""
Build the urls with which the platform connects to Redis.

A Redis server has numbered databases, of which the url selects one. Smarter uses a separate database for each purpose,
so that clearing the cache deletes neither the queued tasks nor the sessions of signed-in users:

- 0: the Celery broker, ``CELERY_BROKER_URL``
- 1: the Django cache, ``CACHES["default"]``
- 2: user sessions, ``CACHES["sessions"]``

The settings modules in :mod:`smarter.settings` build these urls. They contain the password of Redis, and must not be
logged.
"""

from typing import Optional
from urllib.parse import quote, urlsplit, urlunsplit


def redis_url_with_database(url: str, database: int) -> str:
    """
    Select another database in a Redis url.

    .. code-block:: python

        redis_url_with_database("redis://:secret@smarter-redis:6379/1", 2)
        # "redis://:secret@smarter-redis:6379/2"

    :param url: The url, with or without a database.
    :param database: The number of the database.
    :returns: The url, whose other parts are unchanged.
    """
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, f"/{database}", parts.query, parts.fragment))


def redis_server_url(host_and_port: str, username: Optional[str], password: str) -> str:
    """
    Build the url of a Redis server, without a database.

    The credentials are percent-encoded, because a generated password can contain characters that have a meaning in a
    url, such as ``/`` or ``@``.

    .. code-block:: python

        redis_server_url("smarter-redis:6379", None, "a/b")     # "redis://:a%2Fb@smarter-redis:6379"
        redis_server_url("smarter-redis:6379", "tools", "pwd")  # "redis://tools:pwd@smarter-redis:6379"

    :param host_and_port: The server, e.g. ``smarter-redis:6379``.
    :param username: The Redis user, or None for the ``default`` user. See
        :class:`~smarter.common.conf.settings.cache.RedisAclUsers`.
    :param password: The password of the user.
    :returns: The url. Append ``/<number>`` to select a database.
    """
    quoted_password = quote(password, safe="")
    user = ""
    if username:
        user = quote(username, safe="")
    url = f"redis://{user}:{quoted_password}@{host_and_port}"
    return url


__all__ = ["redis_server_url", "redis_url_with_database"]
