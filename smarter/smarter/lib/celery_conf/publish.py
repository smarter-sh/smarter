"""
Queue Celery tasks through the circuit breaker of the broker.

If the broker doesn't respond, ``task.delay()`` blocks until the ``socket_timeout`` of
:data:`smarter.settings.base.celery.CELERY_BROKER_TRANSPORT_OPTIONS` has elapsed. :func:`delay_through_breaker` prevents
each request from waiting for this timeout: after a failure, further attempts fail immediately while the breaker is
open.

The breaker is that of the broker's Redis server, from :mod:`smarter.lib.cache.client`. If the cache uses the same
server, both share the breaker. Callers must handle the error as they would for an unavailable broker. For example,
:func:`smarter.apps.core.journal.tasks.queue.queue_journal_entry` saves the entry itself.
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

    :returns: The breaker, which is also that of the cache if both use the same server.
    """
    breaker = get_breaker(settings.CELERY_BROKER_URL, settings.CACHE_CIRCUIT_BREAKER_SECONDS)
    return breaker


def broker_open_error() -> KombuOperationalError:
    """
    Return the exception that is raised while the circuit breaker is open.

    It has the same type and cause as the exception that Celery raises if the broker is unavailable.

    :returns: The exception.
    """
    cause = RedisConnectionError("Redis can't be reached: the broker's circuit breaker is open")
    error = KombuOperationalError(str(cause))
    error.__cause__ = cause
    return error


def delay_through_breaker(task: Task, *args: Any, **kwargs: Any) -> AsyncResult:
    """
    Queue a task as ``task.delay(*args, **kwargs)`` does, but through the broker's circuit breaker.

    :param task: The Celery task.
    :param args: The positional arguments of the task.
    :param kwargs: The keyword arguments of the task.
    :returns: The result of ``task.delay()``.
    :raises kombu.exceptions.OperationalError: If the broker is unavailable. The exception is raised immediately if the
        breaker is open.
    """
    command = functools.partial(task.delay, *args, **kwargs)
    breaker = broker_breaker()
    result = breaker.call(command, broker_open_error)
    return result


__all__ = ["broker_breaker", "broker_open_error", "delay_through_breaker"]
