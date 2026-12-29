"""
Broadcast messages from any Smarter process to the web server processes, using Redis Pub/Sub.

Django signals are delivered only within the process that sends them. When a Celery worker does something that an open
browser page should reflect, the event must reach the web server process that holds the browser's connection. This module
provides that transport.

- :func:`publish` sends a message to a named channel. It can be called from any process, and it suppresses Redis errors, so it
  is safe to call from a signal receiver.
- :class:`Broadcast` receives messages in a web server process. It maintains a single Redis subscription per process,
  covering every channel that shares a prefix, and distributes each message to the listeners of its channel.
- :class:`Listener` is the message queue of a single open HTTP response.

Listeners wait on the event loop, so an open response consumes neither a thread nor a Redis connection of its own.

Delivery is best effort. Redis Pub/Sub does not store messages: a message published while a channel has no listeners, or
while Redis is unavailable, is discarded. Consumers must therefore treat messages as notifications, and read the authoritative
state from the database.

:mod:`smarter.lib.django.http.event_stream` builds on this module to stream events to browsers.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Optional

from django.conf import settings
from django_redis import get_redis_connection
from redis.asyncio import Redis as AsyncRedis
from redis.asyncio.client import PubSub
from redis.exceptions import RedisError

from smarter.lib import logging

from .client import circuit_open_error, get_breaker
from .exceptions import CACHE_EXCEPTIONS

logger = logging.getSmarterLogger(__name__)

POLL_SECONDS = 5.0
"""The timeout, in seconds, of each read from the Redis subscription."""

HEALTH_CHECK_SECONDS = 15
"""The interval, in seconds, between health checks (``PING``) on an idle subscription.

Health checks detect a connection that was dropped without being closed, e.g. by a network failure.
"""

MAXIMUM_WAITING = 500
"""The maximum number of undelivered messages that a listener may accumulate.

A listener that exceeds this limit, typically because the browser's connection is too slow, is closed.
"""


class BroadcastUnavailableError(Exception):
    """
    Raised by :meth:`Broadcast.listen` if Redis is unavailable, so that no messages can be received.

    The caller should end its response. Browsers reconnect to an event stream automatically, and so retry the
    subscription.
    """


def redis_url() -> str:
    """
    Return the connection URL of the Redis server that backs Django's default cache.

    The URL contains the Redis password, so it must never be logged.

    :returns: The connection URL.
    """
    location = settings.CACHES["default"]["LOCATION"]
    return str(location)


def publish(channel: str, message: str) -> bool:
    """
    Publish a message to a channel.

    Redis errors are logged and suppressed. The call goes through the cache's circuit breaker, so it fails immediately,
    without a network round trip, during a known Redis outage.

    :param channel: The name of the channel.
    :param message: The message to publish.
    :returns: True if Redis accepted the message, regardless of whether the channel has any listeners.
    """

    def send() -> None:
        """Publish the message through the connection of Django's default cache."""
        get_redis_connection("default").publish(channel, message)

    breaker = get_breaker(redis_url(), settings.CACHE_CIRCUIT_BREAKER_SECONDS)
    try:
        breaker.call(send, circuit_open_error)
    except CACHE_EXCEPTIONS as e:
        # log only the exception's class, because its message may contain the Redis hostname.
        logger.warning("a message to %s was dropped: %s", channel, type(e).__name__)
        return False
    return True


class Listener:
    """
    The messages that wait to be sent to one browser.

    An open HTTP response has a listener of its own, so that a slow browser delays only itself. :class:`Broadcast` adds
    messages with :meth:`give`, and the response retrieves them with :meth:`next`. The queue contains at most
    :data:`MAXIMUM_WAITING` messages. If a browser is too slow to receive them, the listener is closed instead of
    consuming more and more memory.
    """

    def __init__(self) -> None:
        """Initialize an open listener with an empty queue."""
        self.messages: asyncio.Queue[Optional[str]] = asyncio.Queue(maxsize=MAXIMUM_WAITING)
        self.is_ended = False

    def give(self, message: str) -> None:
        """
        Queue a message for delivery, or close the listener if its queue is full.

        :param message: The message to queue.
        """
        try:
            self.messages.put_nowait(message)
        except asyncio.QueueFull:
            self.end()

    def end(self) -> None:
        """
        Close the listener.

        Undelivered messages are discarded, because the client reloads its state when it reconnects. A None sentinel is
        then queued, which wakes a pending call to :meth:`next`.
        """
        while not self.messages.empty():
            self.messages.get_nowait()
        self.is_ended = True
        self.messages.put_nowait(None)

    async def next(self, seconds: float) -> Optional[str]:
        """
        Wait for the next message.

        :param seconds: The maximum time to wait, in seconds.
        :returns: The message, or None if the wait timed out or the listener was closed. Check :attr:`is_ended` to
            distinguish between the two.
        """
        try:
            return await asyncio.wait_for(self.messages.get(), timeout=seconds)
        except TimeoutError:
            return None


class Broadcast:
    """
    A Redis subscription shared by all of the open responses in a process.

    The subscription is opened for the first listener and closed after the last one leaves. If the connection to Redis is
    lost, all listeners are closed, and the next call to :meth:`listen` opens a new subscription.

    :param prefix: The prefix shared by the names of all of its channels.
    """

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        self.listeners: dict[str, set[Listener]] = {}
        self.reader: Optional[asyncio.Task[None]] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.subscribed: Optional[asyncio.Future[bool]] = None

    @property
    def count(self) -> int:
        """The number of open listeners, across all channels."""
        return sum(len(listeners) for listeners in self.listeners.values())

    def dispatch(self, channel: str, message: str) -> None:
        """
        Deliver a message to every listener of a channel.

        :param channel: The name of the channel.
        :param message: The message to deliver.
        """
        for listener in self.listeners.get(channel, set()):
            listener.give(message)

    async def subscribe(self, pubsub: PubSub, subscribed: "asyncio.Future[bool]") -> None:
        """
        Subscribe to the prefix, then dispatch messages until the task is cancelled or the connection fails.

        :param pubsub: The Redis Pub/Sub connection.
        :param subscribed: A future that is resolved to True once Redis confirms the subscription. Messages published
            before that point are not received.
        """
        await pubsub.psubscribe(f"{self.prefix}*")
        while True:
            message = await pubsub.get_message(timeout=POLL_SECONDS)
            if message is None:
                continue
            if message["type"] == "psubscribe" and not subscribed.done():
                subscribed.set_result(True)
            elif message["type"] == "pmessage":
                self.dispatch(message["channel"], message["data"])

    async def read(self, subscribed: "asyncio.Future[bool]") -> None:
        """
        Run the subscription as a background task, and close all listeners if the connection to Redis is lost.

        :param subscribed: A future that is resolved to True once Redis confirms the subscription, or to False if the
            subscription cannot be established.
        """
        client = AsyncRedis.from_url(
            redis_url(),
            decode_responses=True,
            socket_connect_timeout=settings.CACHE_SOCKET_CONNECT_TIMEOUT,
            socket_keepalive=True,
            health_check_interval=HEALTH_CHECK_SECONDS,
        )
        pubsub = client.pubsub()
        try:
            await self.subscribe(pubsub, subscribed)
        except (RedisError, OSError) as e:
            logger.warning("lost the subscription to %s (%s): ending its streams.", self.prefix, type(e).__name__)
        finally:
            # reset the state first, so that the next listener opens a new subscription.
            if self.subscribed is subscribed:
                self.reader = None
                self.subscribed = None
                ended, self.listeners = self.listeners, {}
                for listeners in ended.values():
                    for listener in listeners:
                        listener.end()
            if not subscribed.done():
                subscribed.set_result(False)
            try:
                await pubsub.aclose()  # type: ignore[no-untyped-call]
                await client.aclose()
            except (RedisError, OSError):
                logger.debug("the subscription to %s was already closed.", self.prefix)

    async def begin(self) -> bool:
        """
        Open the subscription if necessary, and wait for Redis to confirm it.

        :returns: True if the subscription is active, or False if Redis is unavailable.
        """
        loop = asyncio.get_running_loop()
        if self.loop is not loop:
            # tasks and futures are bound to their event loop, so discard those of a previous loop, e.g. another test's.
            self.loop = loop
            self.reader = None
            self.subscribed = None
        if self.subscribed is None:
            self.subscribed = loop.create_future()
            self.reader = loop.create_task(self.read(self.subscribed))
        # shield the shared future: a client that disconnects must cancel only its own wait, not that of other clients.
        is_subscribed: bool = await asyncio.shield(self.subscribed)
        return is_subscribed

    def leave(self, channel: str, listener: Listener) -> None:
        """
        Remove a listener, and close the subscription if no listeners remain.

        :param channel: The name of the channel.
        :param listener: The listener to remove.
        """
        listeners = self.listeners.get(channel)
        if listeners is not None:
            listeners.discard(listener)
            if not listeners:
                del self.listeners[channel]
        if self.count == 0 and self.reader is not None:
            reader = self.reader
            self.reader = None
            self.subscribed = None
            reader.cancel()

    @asynccontextmanager
    async def listen(self, channel: str) -> AsyncGenerator[Listener]:
        """
        Listen to a channel for the duration of an ``async with`` block.

        :param channel: The full name of the channel, including the prefix.
        :yields: The listener, once the subscription is active.
        :raises BroadcastUnavailableError: If Redis is unavailable.
        """
        listener = Listener()
        self.listeners.setdefault(channel, set()).add(listener)
        try:
            if not await self.begin():
                raise BroadcastUnavailableError()
            yield listener
        finally:
            self.leave(channel, listener)


__all__ = ["MAXIMUM_WAITING", "Broadcast", "BroadcastUnavailableError", "Listener", "publish"]
