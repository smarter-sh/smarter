"""
Functions that build Redis urls.

Smarter uses a separate numbered database of its Redis server for each purpose, so that one can be cleared without
affecting the others: 0 for the Celery broker, 1 for the Django cache, and 2 for user sessions. See ``CACHES`` and
``CELERY_BROKER_URL`` in :mod:`smarter.settings.base`.
"""

from typing import Optional
from urllib.parse import quote, urlsplit, urlunsplit


def redis_url_with_database(url: str, database: int) -> str:
    """
    Replace the database in a Redis url.

    :param url: The url, e.g. ``redis://:secret@smarter-redis:6379/1``.
    :param database: The number of the database, e.g. ``2``.
    :returns: The url, e.g. ``redis://:secret@smarter-redis:6379/2``.
    """
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, f"/{database}", parts.query, parts.fragment))


def redis_server_url(host_and_port: str, username: Optional[str], password: str) -> str:
    """
    Return the url of a Redis server, with credentials and without a database.

    The credentials are percent-encoded.

    :param host_and_port: The server, e.g. ``smarter-redis:6379``.
    :param username: The Redis ACL user, e.g. ``tools``, or None for the ``default`` user.
    :param password: The password of the user.
    :returns: The url, e.g. ``redis://tools:secret@smarter-redis:6379``.
    """
    quoted_password = quote(password, safe="")
    user = ""
    if username:
        user = quote(username, safe="")
    url = f"redis://{user}:{quoted_password}@{host_and_port}"
    return url


__all__ = ["redis_server_url", "redis_url_with_database"]
