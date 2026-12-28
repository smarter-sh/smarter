"""
A django-redis client with a circuit breaker, which fails immediately while Redis is unreachable.

Code that handles requests can work without the cache (:mod:`smarter.lib.cache.exceptions`). However, if Redis doesn't
respond, e.g. while its pod moves to another node, each command blocks until its socket timeout expires. A request
executes about 25 commands, so it would take minutes. The circuit breaker limits this to the first command that times
out.

**How it works**

:class:`CircuitBreakerClient` extends the ``DefaultClient`` of django-redis. Each Redis server has one
:class:`CircuitBreaker` per process, shared by all threads, which is in one of three states:

1. **Closed**: all commands are sent to Redis. If one fails because Redis is unreachable (:func:`is_unreachable`), the
   breaker opens and logs a warning.
2. **Open**: for ``CIRCUIT_BREAKER_SECONDS``, every command fails immediately with a ``ConnectionInterrupted``
   exception, the same one that django-redis raises during an outage. Callers therefore need no additional error
   handling.
3. **Half open**: when the interval has elapsed, a single trial command is sent to Redis, while the others continue to
   fail immediately. If it succeeds, the breaker closes. If it fails, the breaker remains open for another interval.

An error response from Redis, such as a ``ResponseError``, proves that the server is reachable, and doesn't open the
breaker.

**Where it is used**

``CACHE_OPTIONS`` in :mod:`smarter.settings.base` sets the class as the ``CLIENT_CLASS`` of the ``default`` and
``sessions`` caches. It therefore applies to ``@cache_results``, ``lazy_cache``, waffle, rate limits and sessions.
Celery's broker is usually the same server, so :func:`smarter.lib.celery_conf.publish.delay_through_breaker` queues
tasks through the same breaker.
"""

# Use the standard library's logging. Django can access its cache while smarter.lib.logging is still being
# imported, e.g. to read a waffle switch, so importing it here would be circular.
import contextvars
import functools
import logging
import os
import threading
import time
from collections.abc import Callable
from typing import Any, Optional, TypeVar, cast
from urllib.parse import urlsplit

from django_redis.client import DefaultClient
from django_redis.exceptions import ConnectionInterrupted
from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

from smarter.lib.logging.waffle_switched_logger import WaffleSwitchedLoggerWrapper

logger = WaffleSwitchedLoggerWrapper(logging.getLogger(__name__))

DEFAULT_CIRCUIT_BREAKER_SECONDS = 5.0
"""
The time, in seconds, that a breaker remains open.

It applies if the cache's ``OPTIONS`` don't set ``CIRCUIT_BREAKER_SECONDS``.
"""

UNREACHABLE_EXCEPTIONS: tuple[type[BaseException], ...] = (
    RedisConnectionError,
    RedisTimeoutError,
    TimeoutError,
    KombuOperationalError,
)
"""
The exceptions that indicate that Redis is unreachable: connection errors and timeouts.

Kombu raises its ``OperationalError`` when it can't connect to the broker to publish a Celery task.
"""

REDIS_ANSWERED_EXCEPTIONS: tuple[type[BaseException], ...] = (ConnectionInterrupted, RedisError)
"""
The exceptions that indicate an error response from a reachable server.

They don't if :func:`is_unreachable` returns True.
"""

GUARDED_COMMANDS: tuple[str, ...] = (
    "set",
    "incr_version",
    "add",
    "get",
    "persist",
    "expire",
    "pexpire",
    "pexpire_at",
    "expire_at",
    "delete",
    "delete_pattern",
    "delete_many",
    "clear",
    "get_many",
    "set_many",
    "incr",
    "decr",
    "ttl",
    "pttl",
    "has_key",
    "keys",
    "sadd",
    "scard",
    "sdiff",
    "sdiffstore",
    "sinter",
    "sinterstore",
    "smismember",
    "sismember",
    "smembers",
    "smove",
    "spop",
    "srandmember",
    "srem",
    "sscan",
    "sunion",
    "sunionstore",
    "touch",
    "hset",
    "hdel",
    "hlen",
    "hkeys",
    "hexists",
    "zadd",
    "zcard",
    "zcount",
    "zincrby",
    "zpopmax",
    "zpopmin",
    "zrange",
    "zrangebyscore",
    "zrank",
    "zrem",
    "zremrangebyscore",
    "zrevrange",
    "zrevrangebyscore",
    "zscore",
)
"""The methods of ``DefaultClient`` that send a command to Redis, which :func:`guarded` wraps."""

UNGUARDED_COMMANDS: tuple[str, ...] = ("lock", "iter_keys", "sscan_iter")
"""
The methods of ``DefaultClient`` that bypass the breaker, because they don't access Redis when they are called.

``lock()`` returns a lock that accesses Redis when it is acquired. The ``iter`` methods return generators, which access
Redis during iteration. Code that handles requests uses none of them.
"""

_inside_guarded_call: contextvars.ContextVar[bool] = contextvars.ContextVar("_inside_guarded_call", default=False)
"""
Whether the current thread or task is executing a guarded command.

Some commands call others, e.g. ``add()`` calls ``set()``. The nested command bypasses the breaker. Otherwise it would
be counted twice, or rejected as a second trial while the breaker is half open.
"""

CallableType = TypeVar("CallableType", bound=Callable[..., Any])
ResultType = TypeVar("ResultType")


MAX_CAUSE_DEPTH = 5
"""The maximum number of ``__cause__`` references that :func:`is_unreachable` follows."""


def is_unreachable(error: BaseException) -> bool:
    """
    Return whether an exception indicates that Redis is unreachable.

    Libraries wrap the exceptions of redis-py: django-redis in ``ConnectionInterrupted``, and kombu in
    ``OperationalError``. The function therefore also examines the exception's chain of causes.

    :param error: The exception that a command raised.
    :returns: True for a connection error or a timeout. False for any other exception, e.g. an error response from
        Redis.
    """
    current: Optional[BaseException] = error
    depth = 0
    while current is not None and depth <= MAX_CAUSE_DEPTH:
        if isinstance(current, UNREACHABLE_EXCEPTIONS):
            return True
        current = current.__cause__
        depth += 1
    return False


def circuit_open_error() -> ConnectionInterrupted:
    """
    Create the exception that a command raises while the breaker is open.

    It is a ``ConnectionInterrupted`` caused by a ``ConnectionError`` of redis-py, as django-redis raises during an
    outage. The cache may re-raise the cause instead. :data:`smarter.lib.cache.exceptions.CACHE_EXCEPTIONS` includes
    both.

    :returns: The exception.
    """
    cause = RedisConnectionError("Redis can't be reached: the cache's circuit breaker is open")
    error = ConnectionInterrupted(connection=None)
    error.__cause__ = cause
    return error


class CircuitBreaker:
    """
    Stop sending commands to a Redis server that is unreachable, so that each caller doesn't wait for a timeout.

    A breaker counts as closed while the server is reachable. If a command fails to reach it, the breaker opens, and
    subsequent commands fail immediately. After ``open_seconds``, one command is sent as a trial, and its result either
    closes the breaker or keeps it open. All threads of a process share the breaker of a server, see
    :func:`get_breaker`. :mod:`smarter.lib.cache.client` describes the states in detail.

    .. code-block:: python

        breaker = get_breaker(url, open_seconds=10)
        breaker.call(functools.partial(task.delay, payload), circuit_open_error)

    :param name: The name of the server in log messages, e.g. ``smarter-redis:6379``. It must not be the URL, which can
        contain a password.
    :param open_seconds: The time, in seconds, that the breaker remains open before it allows a trial command.
    """

    def __init__(self, name: str, open_seconds: float) -> None:
        self.name = name
        self.open_seconds = open_seconds
        self.opened_at: Optional[float] = None
        """The time of the most recent failure, from ``time.monotonic()``, or None if the breaker is closed."""
        self.first_opened_at: Optional[float] = None
        """The start of the current outage, from which its duration is calculated, or None if the breaker is closed."""
        self.trial_in_flight = False
        """Whether a trial command is being executed."""
        self._lock = threading.Lock()

    @property
    def is_open(self) -> bool:
        """
        Return whether the breaker is open or half open.

        :returns: True if a command failed because Redis was unreachable, and none has succeeded since.
        """
        return self.opened_at is not None

    def allow(self) -> bool:
        """
        Return whether a command may be sent to Redis.

        When the breaker has been open for ``open_seconds``, the first call returns True, and thereby starts the trial.

        :returns: True if the breaker is closed, or if the command is the trial. Otherwise False.
        """
        with self._lock:
            if self.opened_at is None:
                return True
            if self.trial_in_flight:
                return False
            open_for = time.monotonic() - self.opened_at
            if open_for < self.open_seconds:
                return False
            self.trial_in_flight = True
            return True

    def record_success(self) -> None:
        """Close the breaker after a successful command, and log the duration of the outage."""
        with self._lock:
            self.trial_in_flight = False
            if self.opened_at is None:
                return
            outage_began = self.first_opened_at
            if outage_began is None:
                outage_began = self.opened_at
            outage_seconds = time.monotonic() - outage_began
            self.opened_at = None
            self.first_opened_at = None
        logger.info("Redis at %s answers again after %.1f seconds", self.name, outage_seconds)

    def record_failure(self, error: BaseException) -> None:
        """
        Open the breaker, or extend an outage by another interval, after a command failed to reach Redis.

        Only the first failure of an outage is logged as a warning.

        :param error: The exception that the command raised.
        """
        now = time.monotonic()
        with self._lock:
            self.trial_in_flight = False
            was_open = self.opened_at is not None
            self.opened_at = now
            if not was_open:
                self.first_opened_at = now
        if was_open:
            logger.debug("Redis at %s still can't be reached: %s", self.name, error)
            return
        # an outage isn't a bug, so log a single line without a traceback.
        logger.warning(
            "Redis at %s can't be reached, so its commands fail fast and it is retried every %s seconds: %s",
            self.name,
            self.open_seconds,
            error,
        )

    def record_no_verdict(self) -> None:
        """
        End a trial that failed before it reached Redis, e.g. because a value couldn't be pickled.

        The breaker remains open, and the next command becomes the trial.
        """
        with self._lock:
            self.trial_in_flight = False

    def record_error(self, error: BaseException) -> None:
        """
        Update the breaker after a command raised an exception.

        :param error: The exception.
        """
        if is_unreachable(error):
            self.record_failure(error)
            return
        if isinstance(error, REDIS_ANSWERED_EXCEPTIONS):
            # an error response, e.g. a ResponseError for a wrong type, proves that the server is reachable.
            self.record_success()
            return
        # the command failed before it was sent, e.g. while pickling a value.
        self.record_no_verdict()

    def call(self, command: Callable[[], ResultType], open_error: Callable[[], BaseException]) -> ResultType:
        """
        Execute a function that accesses the server, unless the breaker is open.

        :param command: The function, which takes no arguments, e.g. ``functools.partial(task.delay, payload)``.
        :param open_error: Creates the exception to raise while the breaker is open, e.g. :func:`circuit_open_error`.
        :returns: The result of the function.
        :raises BaseException: The exception that ``open_error`` returns, or any that the function raises.
        """
        if not self.allow():
            raise open_error()
        try:
            result = command()
        except BaseException as error:
            self.record_error(error)
            raise
        self.record_success()
        return result


_breakers: dict[str, CircuitBreaker] = {}
"""The breaker of each Redis server that the process has used, by its :func:`server_name`."""

_breakers_lock = threading.Lock()


def server_name(location: str) -> str:
    """
    Return the host and port of a Redis server, without its credentials and database.

    The ``default`` and ``sessions`` caches are two databases of the same server, and therefore share a breaker.

    :param location: The URL of the server, e.g. ``redis://user:password@smarter-redis:6379/1``.
    :returns: The host and port, e.g. ``smarter-redis:6379``, or the path of a Unix socket.
    """
    parts = urlsplit(location)
    if parts.hostname is None:
        return parts.path
    if parts.port is None:
        return parts.hostname
    name = f"{parts.hostname}:{parts.port}"
    return name


def get_breaker(location: str, open_seconds: float) -> CircuitBreaker:
    """
    Return the breaker of a Redis server, and create it if it doesn't exist.

    :param location: The URL of the server, e.g. a cache's ``LOCATION``.
    :param open_seconds: The time, in seconds, that a new breaker remains open after a failure. An existing breaker
        keeps its own value.
    :returns: The breaker, which all threads of the process share.
    """
    name = server_name(location)
    with _breakers_lock:
        breaker = _breakers.get(name)
        if breaker is None:
            breaker = CircuitBreaker(name, open_seconds)
            _breakers[name] = breaker
    return breaker


def reset_breakers() -> None:
    """
    Delete all breakers, and replace the lock that protects them.

    It runs in every forked process, such as a child process of a Celery worker. The process inherits a copy of the
    parent's breakers, and any of their locks may have been held at the time of the fork. Tests call it to isolate
    themselves from each other.
    """
    global _breakers_lock  # pylint: disable=global-statement
    _breakers_lock = threading.Lock()
    _breakers.clear()


os.register_at_fork(after_in_child=reset_breakers)


def guarded(method: CallableType) -> CallableType:
    """
    Wrap a method of ``DefaultClient`` so that it is executed through the client's breaker.

    :param method: The method, e.g. ``DefaultClient.get``.
    :returns: The wrapped method, which raises :func:`circuit_open_error` while the breaker is open.
    """

    @functools.wraps(method)
    def wrapper(self: "CircuitBreakerClient", *args: Any, **kwargs: Any) -> Any:
        """
        Execute the method through the client's breaker.

        A guarded method that calls another executes it directly, so that one command counts once.

        :param args: The method's positional arguments.
        :param kwargs: Its keyword arguments.
        :returns: The method's result.
        """
        if _inside_guarded_call.get():
            return method(self, *args, **kwargs)

        command = functools.partial(method, self, *args, **kwargs)
        token = _inside_guarded_call.set(True)
        try:
            result = self.breaker.call(command, circuit_open_error)
        finally:
            _inside_guarded_call.reset(token)
        return result

    return cast(CallableType, wrapper)


class CircuitBreakerClient(DefaultClient):
    """
    The Redis client of Smarter's caches, whose commands fail immediately while Redis is unreachable.

    ``CIRCUIT_BREAKER_SECONDS`` in the cache's ``OPTIONS`` sets the time that the breaker remains open. See
    :data:`smarter.settings.base.cache.CACHE_CIRCUIT_BREAKER_SECONDS`, and :mod:`smarter.lib.cache.client` for how the
    breaker works.
    """

    def __init__(self, server, params: dict[str, Any], backend) -> None:
        """
        Initialize the client, and read the breaker's settings from the cache's configuration.

        :param server: The ``LOCATION`` of the cache: one Redis URL, or several.
        :param params: The cache's configuration, including its ``OPTIONS``.
        :param backend: The cache backend that uses the client.
        """
        super().__init__(server, params, backend)
        self.breaker_seconds = float(self._options.get("CIRCUIT_BREAKER_SECONDS", DEFAULT_CIRCUIT_BREAKER_SECONDS))
        self.breaker_location = self._server[0]

    @property
    def breaker(self) -> CircuitBreaker:
        """
        Return the breaker of the cache's Redis server.

        Django keeps a client for the lifetime of each thread. The breaker is therefore looked up for every command, so
        that existing clients use the new one after :func:`reset_breakers`.

        :returns: The breaker, which all clients of the server share.
        """
        breaker = get_breaker(self.breaker_location, self.breaker_seconds)
        return breaker


for _command_name in GUARDED_COMMANDS:
    _command = getattr(DefaultClient, _command_name)
    setattr(CircuitBreakerClient, _command_name, guarded(_command))


__all__ = [
    "CircuitBreaker",
    "CircuitBreakerClient",
    "DEFAULT_CIRCUIT_BREAKER_SECONDS",
    "GUARDED_COMMANDS",
    "UNGUARDED_COMMANDS",
    "REDIS_ANSWERED_EXCEPTIONS",
    "UNREACHABLE_EXCEPTIONS",
    "circuit_open_error",
    "get_breaker",
    "guarded",
    "is_unreachable",
    "reset_breakers",
    "server_name",
]
