"""
Publish log records to Redis, for the real-time log streams of the web console.

:class:`RedisLogHandler` adds each log record to a queue. A background thread, :func:`redis_worker`, publishes the
queued records in batches, so that logging never waits for Redis. Each record is published to a global channel, and, if
it was logged during a user's request, to a channel of that user. For each channel, the most recent records are also
kept in a Redis stream, which expires.

The context variables :obj:`user_id_context`, :obj:`request_id_context` and :obj:`session_key_context` associate a
record with the user, request and chat during which it was logged.
:class:`~smarter.lib.logging.middleware.SmarterRequestLogContextMiddleware` sets them.

If the queue is full, or Redis is unavailable, records are dropped. The remaining records are published when the process
exits.

**Example:**

.. code-block:: python

    LOGGING = {
        "handlers": {
            "redis": {
                "level": smarter_settings.log_level_name,
                "class": "smarter.lib.logging.RedisLogHandler",
                "formatter": "standard",
            },
        },
    }
"""

import atexit
import json as std_json

# The standard library's logging, not smarter.lib.logging: this module is imported while the
# smarter.lib.logging package is still initializing, so importing the package here would be circular.
import logging
import os
import queue
import re
import sys
import threading
import uuid
from contextvars import ContextVar
from typing import TYPE_CHECKING, Callable, Optional, ParamSpec, TypedDict, TypeVar

from django.core.exceptions import ImproperlyConfigured
from django_redis import get_redis_connection

from .utils import formatted_caller_name
from .waffle_switched_logger import WaffleSwitchedLoggerWrapper

if TYPE_CHECKING:
    from redis import Redis

CONTEXT_NAME = "user_id"
"""The name of :data:`user_id_context`."""

REQUEST_ID_CONTEXT_NAME = "request_id"
"""The name of :data:`request_id_context`."""

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
"""
The format of a request id: 1 to 64 letters, digits, underscores and hyphens.

The browser sends the request id in the ``X-Smarter-RequestId`` header, so it is validated before it is added to log
records.
"""
SESSION_KEY_CONTEXT_NAME = "session_key"
"""The name of :data:`session_key_context`."""

SESSION_KEY_PATTERN = re.compile(r"^[a-fA-F0-9]{64}$")
"""
The format of a chat session key: 64 hexadecimal digits.

The client sends the session key, e.g. as a query parameter, so it is validated before it is added to log records.
"""
CHANNEL_PREFIX = "logs"
"""The first part of the name of every pub/sub channel, e.g. ``logs`` in ``logs:global``."""

GLOBAL_LOG_CHANNEL = "global"
"""The name of the channel to which every log record is published."""

MAX_BATCH = 100
"""The maximum number of records that the worker publishes at once."""

MAX_QUEUE_SIZE = 10000
"""The maximum number of records that wait to be published.

If the queue is full, new records are dropped.
"""

LOG_QUEUE_TIMEOUT = 0.05
"""The time, in seconds, for which the worker waits for the first record of a batch."""

WORKER_QUEUE_TIMEOUT = 1.00
"""The time, in seconds, for which the process waits for the worker to finish when it exits."""

USER_STREAM_TTL_SECONDS = (
    1 * 60 * 60
)  # 1 hour for user/job-specific streams, which are expected to be consumed and then expire
"""The time after which the stream of a user or job expires, in seconds (one hour)."""

GLOBAL_STREAM_TTL_SECONDS = (
    24 * 60 * 60
)  # 24 hours for the global stream, which is more of a firehose and may be consumed by multiple clients with different latencies
"""The time after which the stream of the global channel expires, in seconds (24 hours)."""

logger = WaffleSwitchedLoggerWrapper(logging.getLogger(__name__))


class LogQueueItem(TypedDict):
    """
    A log record that waits in :data:`log_queue` until the worker publishes it.

    The queue separates logging from Redis, so that a slow connection to Redis doesn't delay the code that logs.
    """

    channel: str
    """The pubsub channel to publish to, e.g. ``logs:global``."""
    data: str
    """The record, as compact JSON."""


_redis_client: Optional["Redis"] = None
"""The Redis connection, which :func:`get_redis_cache` opens on first use."""
_redis_unconfigured_logged = False
"""Whether :func:`get_redis_cache` has logged that Redis isn't configured."""
_publish_state = {"failing": False}
"""Whether the most recent :func:`flush` failed, so that an outage is logged once instead of once per batch."""
user_id_context: ContextVar[str | None] = ContextVar(CONTEXT_NAME, default=None)
"""The user whose request is being processed, as :func:`get_user_context` represents it, or None outside of a request."""

request_id_context: ContextVar[str | None] = ContextVar(REQUEST_ID_CONTEXT_NAME, default=None)
"""The id of the request that is being processed, from the :data:`~smarter.lib.logging.middleware.REQUEST_ID_HEADER`."""

session_key_context: ContextVar[str | None] = ContextVar(SESSION_KEY_CONTEXT_NAME, default=None)
"""The session key of the chat whose request is being processed."""

log_queue: "queue.Queue[Optional[LogQueueItem]]" = queue.Queue(maxsize=MAX_QUEUE_SIZE)
"""
The log records that are waiting to be published by :func:`redis_worker`.

The value None signals the worker to stop.
"""


def redis_is_ready() -> bool:
    """
    Return whether Redis is configured and accepts connections.

    :returns: True if Redis responds to a ping.
    """
    cache = get_redis_cache()
    if cache is None:
        return False
    try:
        cache.ping()
        return True
    # pylint: disable=broad-except
    except Exception:
        return False


def job_id_factory(prefix: str = "job") -> str:
    """
    Return a new job id, ``<prefix>_<uuid>``.

    :param prefix: The prefix.
    :returns: The job id.
    """
    return f"{prefix}_{str(uuid.uuid4())}"


def valid_request_id(request_id: Optional[str]) -> Optional[str]:
    """
    Return a request id if it matches :data:`REQUEST_ID_PATTERN`.

    :param request_id: The request id, e.g. the value of an ``X-Smarter-RequestId`` header.
    :returns: The request id without surrounding whitespace, or None if it is missing or invalid.
    """
    if not request_id:
        return None
    request_id = request_id.strip()
    if not REQUEST_ID_PATTERN.match(request_id):
        return None
    return request_id


def valid_session_key(session_key: Optional[str]) -> Optional[str]:
    """
    Return a chat session key if it matches :data:`SESSION_KEY_PATTERN`.

    :param session_key: The session key, e.g. the value of a ``session_key`` query parameter.
    :returns: The session key without surrounding whitespace, or None if it is missing or invalid.
    """
    if not session_key:
        return None
    session_key = session_key.strip()
    if not SESSION_KEY_PATTERN.match(session_key):
        return None
    return session_key


def build_channel(name: str) -> str:
    """
    Return the name of a pub/sub channel.

    :param name: The name without its prefix, e.g. a user context such as ``User.ada``.
    :returns: The channel, ``logs:<name>``.
    """
    channel = f"{CHANNEL_PREFIX}:{name}"
    return channel


GLOBAL_CHANNEL = build_channel(GLOBAL_LOG_CHANNEL)
"""The pub/sub channel to which every log record is published."""

POD_NAME = os.getenv("HOSTNAME")
"""The name of the pod or container in which the process runs, which is included in each published record."""


def stream_key(channel: str) -> str:
    """
    Return the key of the Redis stream that stores the recent records of a channel.

    :param channel: The channel.
    :returns: The key, ``stream:<channel>``.
    """
    key = f"stream:{channel}"
    return key


def stream_ttl_seconds(channel: str) -> int | None:
    """
    Return the time to live of a channel's stream, which is renewed whenever records are added.

    :param channel: The channel.
    :returns: :data:`GLOBAL_STREAM_TTL_SECONDS` for the global channel, otherwise :data:`USER_STREAM_TTL_SECONDS`.
    """
    if channel == GLOBAL_CHANNEL:
        return GLOBAL_STREAM_TTL_SECONDS
    return USER_STREAM_TTL_SECONDS


def get_user_channel() -> str:
    """
    Return the user context of the current request.

    :returns: The value of :obj:`user_id_context`, or a new job id if it isn't set.
    """
    user_id = user_id_context.get()
    if user_id:
        return user_id
    return job_id_factory()


def get_user_context(user: object) -> str:
    """
    Return the user context of a user, ``<ClassName>.<username>``.

    The user context names the channel to which the records logged during the user's requests are published.

    :param user: The user, e.g. a Django ``User`` or ``AnonymousUser``. An object without a ``username`` attribute is
        identified by ``str(user)``.
    :returns: The user context, e.g. ``User.ada``.
    """
    if hasattr(user, "username"):
        username = user.username
    else:
        username = str(user)
    return f"{user.__class__.__name__}.{username}"


_P = ParamSpec("_P")
_T = TypeVar("_T")


def bind_log_context(func: Callable[_P, _T]) -> Callable[_P, _T]:
    """
    Return a function that calls ``func`` with the current values of the logging context variables.

    The middleware resets the context variables when it returns, so code that runs later, e.g. the generator of a
    streaming response, would log without them. Bind such code while the request is being handled.

    :param func: The function to bind.
    :returns: A function that sets the context variables, calls ``func``, and restores their previous values.
    """
    user_id = user_id_context.get()
    request_id = request_id_context.get()
    session_key = session_key_context.get()

    def bound(*args: _P.args, **kwargs: _P.kwargs) -> _T:
        """
        Call the function with the captured context, and restore the previous one afterwards.

        :param args: The function's positional arguments.
        :param kwargs: Its keyword arguments.
        :returns: The function's result.
        """
        user_token = user_id_context.set(user_id)
        request_token = request_id_context.set(request_id)
        session_token = session_key_context.set(session_key)
        try:
            return func(*args, **kwargs)
        finally:
            session_key_context.reset(session_token)
            request_id_context.reset(request_token)
            user_id_context.reset(user_token)

    return bound


def get_redis_cache() -> Optional["Redis"]:
    """
    Return the Redis connection of Django's default cache, opening it on first use.

    Early in the startup of a process, Django's cache may not be configured yet. This is logged only once per process,
    because the function is called for every batch of records.

    :returns: The connection, or None if Django's cache isn't configured yet.
    """
    global _redis_client, _redis_unconfigured_logged  # pylint: disable=global-statement

    if _redis_client is None:
        try:
            _redis_client = get_redis_connection("default")
        except ImproperlyConfigured:
            if not _redis_unconfigured_logged:
                _redis_unconfigured_logged = True
                logger.warning(
                    "Redis cache is not configured. Logs will not be published to Redis.",
                )
            return None
    return _redis_client


def flush(buffer: list[LogQueueItem]) -> None:
    """
    Publish a batch of log records to their channels, and add them to the streams of the channels.

    The commands are sent in one pipeline. If it fails, the batch is dropped. Only the first of consecutive failures is
    logged, because the log record of a failure is itself published by this function.

    :param buffer: The records.
    """
    cache = get_redis_cache()
    if cache is None:
        for _ in buffer:
            log_queue.task_done()
        return

    pipe = cache.pipeline()
    # Each stream's ttl is set once per batch, after its last record, not once per record.
    stream_ttls: dict[str, int] = {}
    for payload in buffer:
        channel = payload["channel"]
        key = stream_key(channel)
        pipe.publish(channel, payload["data"])
        pipe.xadd(key, {"data": payload["data"]}, maxlen=1000, approximate=True)
        ttl = stream_ttl_seconds(channel)
        if ttl is not None:
            stream_ttls[key] = ttl
        log_queue.task_done()
    for key, ttl in stream_ttls.items():
        pipe.expire(key, ttl)
    try:
        pipe.execute()
    # pylint: disable=broad-except
    except Exception as e:
        if not _publish_state["failing"]:
            _publish_state["failing"] = True
            # Redis being down is handled here, and Celery and Django report it with
            # their own tracebacks, so one line without a traceback is enough.
            logger.warning(
                "Failed to execute Redis pipeline: %s. Dropping log records until Redis is available.",
                e,
            )
        return
    if _publish_state["failing"]:
        _publish_state["failing"] = False
        logger.info("Redis is available again. Publishing log records.")


def next_batch(timeout: float = LOG_QUEUE_TIMEOUT) -> tuple[list[LogQueueItem], bool]:
    """
    Remove the next batch of records from the queue.

    Waits for the first record, then takes the records that are already queued, up to :data:`MAX_BATCH`.

    :param timeout: The number of seconds to wait for the first record.
    :returns: A tuple of the batch, which may be empty, and whether the worker should stop.
    """
    buffer: list[LogQueueItem] = []
    try:
        item = log_queue.get(timeout=timeout)
    except queue.Empty:
        return buffer, False
    while True:
        if item is None:
            log_queue.task_done()
            return buffer, True
        buffer.append(item)
        if len(buffer) >= MAX_BATCH:
            return buffer, False
        try:
            item = log_queue.get_nowait()
        except queue.Empty:
            return buffer, False


def purge_log_context(context: str) -> None:
    """
    Delete the Redis stream of a logging context.

    :param context: The logging context, e.g. ``User.ada``.
    :raises RuntimeError: If Redis isn't configured.
    """
    cache = get_redis_cache()
    if cache is None:
        raise RuntimeError("Redis cache is not available")
    channel = build_channel(context)
    key = stream_key(channel)
    cache.delete(key)


def redis_worker() -> None:
    """
    Publish the queued log records until the queue signals the worker to stop.

    This is the target of :data:`worker_thread`. Each batch of records, from :func:`next_batch`, is published by
    :func:`flush`.
    """

    logger.debug("Starting Redis log worker thread.")

    while True:
        buffer, stop = next_batch()
        if buffer:
            flush(buffer)
        if stop:
            break


# Module-level background thread for asynchronous Redis log publishing.
# This thread runs the redis_worker function as a daemon to process
# and publish log entries from the queue.
worker_thread = threading.Thread(target=redis_worker, daemon=True)
worker_thread.start()


def shutdown() -> None:
    """
    Stop the worker thread after it has published the remaining records.

    Registered with :mod:`atexit`. Waits up to :data:`WORKER_QUEUE_TIMEOUT` seconds for the thread to finish.
    """
    if not worker_thread.is_alive():
        return
    if not redis_is_ready():
        return
    try:
        log_queue.put_nowait(None)
    except queue.Full:
        logger.exception("Failed to signal Redis log worker thread for shutdown.", exc_info=True)
    worker_thread.join(timeout=WORKER_QUEUE_TIMEOUT)


# Register the shutdown function to be called when the process exits, ensuring
# that the worker thread is signaled to stop and any remaining logs are flushed.
atexit.register(shutdown)


class RedisLogHandler(logging.Handler):
    """
    Publish log records to Redis pub/sub channels.

    Each record is published to :data:`GLOBAL_CHANNEL`. If :obj:`user_id_context` is set, the record is also published
    to the user's channel, ``logs:<user context>``. Records are added to :data:`log_queue` and published by
    :func:`redis_worker`. If the queue is full, the record is dropped.
    """

    dropped_logs = 0
    """The number of records that this process has dropped because :data:`log_queue` was full."""

    publishing_enabled: Optional[bool] = None
    """
    The cached value of ``smarter_settings.app_console_server_logs_enable``, or None if it hasn't been read yet.

    If the setting is off, the web console doesn't stream logs, so they aren't published.
    """

    def is_publishing_enabled(self) -> bool:
        """
        Return whether log records are published to Redis.

        The setting is read when the first record is emitted after Smarter's settings can be imported. Records emitted
        before then aren't published.

        :returns: The value of ``smarter_settings.app_console_server_logs_enable``.
        """
        if self.publishing_enabled is not None:
            return self.publishing_enabled
        try:
            # pylint: disable=import-outside-toplevel
            from smarter.common.conf import smarter_settings

            enabled = bool(smarter_settings.app_console_server_logs_enable)
        # pylint: disable=broad-except
        except Exception:
            # Smarter's settings are still being imported. Ask again on the next record.
            return False
        RedisLogHandler.publishing_enabled = enabled
        return enabled

    def emit(self, record: logging.LogRecord) -> None:
        """
        Add a log record to the queue, for the global channel and the user's channel.

        The published record is a JSON object with the formatted message, level, timestamp, logger and pod, and, if they
        are set, the ``request_id`` and ``session_key`` of the logging context. A record that is logged without a user
        context, e.g. by a Celery task, is published only to the global channel.

        :param record: The log record.
        """
        if not self.is_publishing_enabled():
            return

        user_id = user_id_context.get()

        try:
            # Respect Django logging formatter configuration (e.g. asctime/levelname)
            # for Redis-streamed log output.
            log_entry = self.format(record)

            payload = {
                "message": log_entry,
                "level": record.levelname,
                "timestamp": record.created,
                "logger": record.name,
                "pod": POD_NAME,
            }
            request_id = request_id_context.get()
            if request_id:
                payload["request_id"] = request_id
            session_key = session_key_context.get()
            if session_key:
                payload["session_key"] = session_key

            # The payload holds only strings and numbers, so the standard library's compact
            # encoder is enough. It runs in C, unlike an indented dump.
            data = std_json.dumps(payload, separators=(",", ":"))

            # Publish the log entry to the user's own channel, e.g. for
            # the dashboard's log viewer.
            if user_id:
                log_queue.put_nowait(
                    {
                        "channel": build_channel(user_id),
                        "data": data,
                    }
                )

            # Publish the log entry to a global Redis channel
            # for all logs.
            log_queue.put_nowait(
                {
                    "channel": GLOBAL_CHANNEL,
                    "data": data,
                }
            )

        except queue.Full:
            RedisLogHandler.dropped_logs += 1
            if RedisLogHandler.dropped_logs % 100 == 0:
                # not logged: this handler's own log record would be queued, or dropped, too.
                print(
                    f"{formatted_caller_name(sys._getframe())} the log queue is full: "  # pylint: disable=protected-access
                    f"{RedisLogHandler.dropped_logs} log records were not published to Redis.",
                    file=sys.stderr,
                )
        # pylint: disable=broad-except
        except Exception:
            # Not logged: this handler would receive its own error record. handleError()
            # is the logging module's way to report a handler's failure, on stderr.
            self.handleError(record)


__all__ = [
    "bind_log_context",
    "get_user_context",
    "GLOBAL_LOG_CHANNEL",
    "user_id_context",
    "request_id_context",
    "session_key_context",
    "valid_request_id",
    "valid_session_key",
    "RedisLogHandler",
    "job_id_factory",
]
