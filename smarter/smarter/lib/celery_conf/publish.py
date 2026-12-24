"""
Queue a Celery task from a request's path, without waiting for a broker that can't be reached.

The broker is Redis, usually the same server as the cache. While it drops packets, ``task.delay()`` waits out the
broker's ``socket_timeout`` (see :data:`smarter.settings.base.celery.CELERY_BROKER_TRANSPORT_OPTIONS`) before it raises,
and every request that queues a task waits again: a request that queues a journal entry took more than 30 seconds
(issue #1096).

:func:`delay_through_breaker` sends the task through the circuit breaker of the broker's Redis server, from
:mod:`smarter.lib.cache.client`. When the broker and the cache share a server, they share its breaker, so a cache
command that times out also makes the next publish fail at once, and the other way round. A caller catches the
error as it already does when the broker is down, e.g. :func:`smarter.apps.core.journal.tasks.queue.queue_journal_entry` saves
the entry itself.
"""

import functools
from typing import Any

from celery import Task
from celery.result import AsyncResult
from django.conf import settings
from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import ConnectionError as RedisConnectionError

from smarter.lib.cache.client import CircuitBreaker, get_breaker


def broker_breaker() -> CircuitBreaker:
    """
    Return the circuit breaker of the broker's Redis server.

    :returns: The breaker, shared with the cache when the cache uses the same server.
    """
    breaker = get_breaker(settings.CELERY_BROKER_URL, settings.CACHE_CIRCUIT_BREAKER_SECONDS)
    return breaker


def broker_open_error() -> KombuOperationalError:
    """
    Return the error that a publish raises at once while the broker's breaker is open.

    It is the error that Celery raises when it can't reach the broker, kombu's ``OperationalError``, caused by a
    redis-py ``ConnectionError``.

    :returns: The error.
    """
    cause = RedisConnectionError("Redis can't be reached: the broker's circuit breaker is open")
    error = KombuOperationalError(str(cause))
    error.__cause__ = cause
    return error


def delay_through_breaker(task: Task, *args: Any, **kwargs: Any) -> AsyncResult:
    """
    Queue a task, as ``task.delay(*args, **kwargs)`` does, unless the broker is known to be unreachable.

    :param task: The Celery task, e.g. ``create_journal_entry``.
    :param args: The task's positional arguments.
    :param kwargs: The task's keyword arguments.
    :returns: The task's ``AsyncResult``.
    :raises kombu.exceptions.OperationalError: At once while the broker's breaker is open, or after the broker's
        timeout when the publish couldn't reach it.
    """
    command = functools.partial(task.delay, *args, **kwargs)
    breaker = broker_breaker()
    result = breaker.call(command, broker_open_error)
    return result


__all__ = ["broker_breaker", "broker_open_error", "delay_through_breaker"]
