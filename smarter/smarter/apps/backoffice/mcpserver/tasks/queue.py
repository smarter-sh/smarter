"""
The one place that queues the mcpserver app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else: not by the MCP server's tools, the management command or the tasks
themselves (ADR-030, rule 10, issue #1098). So this module is where to look for what queues a task, and the one place
that a test patches so that nothing reaches a real worker, which would call the GitHub api. Celery Beat sends
``index_repositories`` by its name.
"""

from cache_results import lazy_cache
from django.db import transaction

from smarter.apps.backoffice.mcpserver.services.indexing.indexes import (
    INDEX_QUEUE_TIMEOUT,
)
from smarter.apps.backoffice.mcpserver.services.repositories import (
    ProjectBlog,
    ProjectSource,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .indexing import index_blog, index_repositories, index_repository

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.MCPSERVER_LOGGING]
)


def queue_index_repository(name: str, force: bool = False) -> None:
    """
    Queue the task that brings a repository's index up to date.

    The task is :func:`~smarter.apps.backoffice.mcpserver.tasks.indexing.index_repository`.

    :param name: The repository's name.
    :param force: Index it even if its index is up to date.
    """
    transaction.on_commit(lambda: index_repository.delay(name, force=force))


def queue_index_blog(force: bool = False) -> None:
    """
    Queue the task that brings the blog's index up to date.

    The task is :func:`~smarter.apps.backoffice.mcpserver.tasks.indexing.index_blog`.

    :param force: Index it even if its index is up to date.
    """
    transaction.on_commit(lambda: index_blog.delay(force=force))


def queue_index_repositories(force: bool = False) -> None:
    """
    Queue the task that queues the indexing of every repository, and of the blog.

    The task is :func:`~smarter.apps.backoffice.mcpserver.tasks.indexing.index_repositories`.

    ``manage.py index_smarter_project --queue`` calls it.

    :param force: Index each one even if its index is up to date.
    """
    transaction.on_commit(lambda: index_repositories.delay(force=force))


def queue_indexing_key(name: str) -> str:
    """
    Return the cache key that remembers that a repository was queued for indexing.

    It is named after :mod:`smarter.apps.backoffice.mcpserver.services.indexing.indexes`, which first defined it, so that
    keys that are already in the cache stay valid.

    :param name: The repository's name, or the blog's.
    :returns: The key.
    """
    key = f"smarter.apps.backoffice.mcpserver.services.indexing.indexes.queue_indexing.{name}"
    return key


def queue_indexing(repository: ProjectSource) -> bool:
    """
    Queue the indexing of a repository, or of the blog, that is not indexed, if it wasn't queued recently.

    It is queued at most once every
    :data:`~smarter.apps.backoffice.mcpserver.services.indexing.indexes.INDEX_QUEUE_TIMEOUT` seconds.

    Many requests may find the same repository not indexed while it is being indexed, so a cache key, added only if it
    is missing, makes sure that only the first of them queues a task. The MCP server's reads call it, through
    :func:`~smarter.apps.backoffice.mcpserver.services.indexing.indexes.ready_indexes`.

    :param repository: The repository, or the blog.
    :returns: True if a task was queued, False if one was queued in the last ``INDEX_QUEUE_TIMEOUT`` seconds.
    """
    key = queue_indexing_key(repository.name)
    is_first = lazy_cache.add(key, True, timeout=INDEX_QUEUE_TIMEOUT)
    if not is_first:
        logger.debug("%s was queued for indexing in the last %s seconds.", repository.name, INDEX_QUEUE_TIMEOUT)
        return False
    if isinstance(repository, ProjectBlog):
        queue_index_blog()
    else:
        queue_index_repository(repository.name)
    return True


__all__ = [
    "queue_index_blog",
    "queue_index_repositories",
    "queue_index_repository",
    "queue_indexing",
]
