"""Test the messages that every process sends to the web servers, through the real Redis."""

import asyncio
import uuid
from unittest.mock import patch

from redis.exceptions import ConnectionError as RedisConnectionError

from smarter.lib.cache import broadcast
from smarter.lib.cache.client import reset_breakers
from smarter.lib.unittest.base_classes import SmarterTestBase

SECONDS = 5.0


class TestBroadcast(SmarterTestBase):
    """Test :mod:`smarter.lib.cache.broadcast`."""

    def setUp(self):
        super().setUp()
        self.prefix = f"smarter:test:{uuid.uuid4().hex}:"
        self.broadcast = broadcast.Broadcast(self.prefix)

    def publish(self, topic: str, message: str) -> bool:
        """Send a message to one of the test's channels."""
        return broadcast.publish(f"{self.prefix}{topic}", message)

    def test_each_listener_hears_its_own_channel(self):
        async def listen():
            async with (
                self.broadcast.listen(f"{self.prefix}1") as first,
                self.broadcast.listen(f"{self.prefix}1") as second,
                self.broadcast.listen(f"{self.prefix}2") as other,
            ):
                self.assertEqual(self.broadcast.count, 3)
                self.assertTrue(await asyncio.to_thread(self.publish, "1", "hello"))
                self.assertEqual(await first.next(SECONDS), "hello")
                self.assertEqual(await second.next(SECONDS), "hello")
                self.assertIsNone(await other.next(0.2))
            self.assertEqual(self.broadcast.count, 0)
            self.assertIsNone(self.broadcast.reader)

        asyncio.run(listen())

    def test_it_begins_again(self):
        """After the last listener has left, and in another event loop, the next one subscribes anew."""

        async def listen(times: int):
            for _ in range(times):
                async with self.broadcast.listen(f"{self.prefix}1") as listener:
                    await asyncio.to_thread(self.publish, "1", "again")
                    self.assertEqual(await listener.next(SECONDS), "again")

        asyncio.run(listen(2))
        asyncio.run(listen(1))

    def test_a_slow_listener_is_ended(self):
        async def fill():
            listener = broadcast.Listener()
            for number in range(broadcast.MAXIMUM_WAITING + 1):
                listener.give(str(number))
            self.assertTrue(listener.is_ended)
            self.assertIsNone(await listener.next(SECONDS))

        asyncio.run(fill())

    def test_a_lost_redis_ends_every_listener(self):
        async def listen():
            async with self.broadcast.listen(f"{self.prefix}1") as listener:
                with patch.object(broadcast.PubSub, "get_message", side_effect=RedisConnectionError("private-host")):
                    # wakes the subscription, whose next read fails.
                    await asyncio.to_thread(self.publish, "1", "last")
                    await asyncio.sleep(0.2)
                self.assertTrue(listener.is_ended)
                self.assertEqual(self.broadcast.count, 0)

        with patch.object(broadcast, "logger") as logger:
            asyncio.run(listen())
        self.assertNotIn("private-host", str(logger.warning.call_args))

    def test_redis_that_cannot_be_reached(self):
        async def listen():
            with self.assertRaises(broadcast.BroadcastUnavailableError):
                async with self.broadcast.listen(f"{self.prefix}1"):
                    self.fail("it listens to nothing")

        with patch.object(broadcast.PubSub, "psubscribe", side_effect=RedisConnectionError("down")):
            asyncio.run(listen())
        self.assertEqual(self.broadcast.count, 0)

    def test_publishing_never_raises(self):
        # the failure opens the process's own breaker, which would fail the next tests' use of Redis for some seconds.
        self.addCleanup(reset_breakers)
        with (
            patch.object(broadcast, "get_redis_connection", side_effect=RedisConnectionError("private-host")),
            patch.object(broadcast, "logger") as logger,
        ):
            self.assertFalse(self.publish("1", "a private message"))
        self.assertNotIn("private", str(logger.warning.call_args))
